"""Anexos no chat do /assistente (21/12/2026): documento, vídeo e imagem.
Pedido: "e em /assistente, devo poder anexar document, video, imagem no chat".

O que vale:
* clipe (ou colar/arrastar) → /assistente/anexos/ sobe um arquivo por vez e já deixa pronto o que o Claude lê;
* imagem vai reduzida (JPEG até 1568 px); PDF vai inteiro até 100 páginas/15 MB (acima, o texto); Word, PowerPoint,
  Excel, CSV, TXT e JSON viram texto; vídeo vira até 8 quadros + o áudio transcrito (com a chave da OpenAI);
* o envio leva os ids; os blocos vão antes da pergunta; a mensagem pode ir só com anexo;
* a última fala com anexo continua inteira nas próximas perguntas (dentro das últimas 6 falas); depois, só o nome;
* só quem anexou abre o arquivo; anexo já enviado não serve para outra mensagem; "Limpar" apaga os arquivos.

Banco sqlite descartável, arquivos em pasta temporária, o Claude e o Whisper são dublês (nada sai para a internet).
Rodar: venv/bin/python -u teste_assistente_anexos_chat.py
"""
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import zipfile
from datetime import timedelta
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-anexos-chat-'))
(PASTA / 'zz_anexos_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-anx'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-anx-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_anexos_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import override_settings, setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
sys.modules.setdefault('anthropic', types.SimpleNamespace(Anthropic=mock.MagicMock()))
from django.core.cache import caches  # noqa: E402
from django.core.files.storage import default_storage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.utils import timezone  # noqa: E402
from PIL import Image  # noqa: E402

from assistente import anexos as ax, claude_client, ferramentas  # noqa: E402
from assistente.models import AnexoAssistente, AssistenteMensagem  # noqa: E402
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


def recusa(func, *a):
    try:
        func(*a)
    except ax.AnexoRecusado as exc:
        return str(exc)
    return ''


def png(largura=300, altura=200, cor=(30, 120, 220)):
    b = io.BytesIO()
    Image.new('RGB', (largura, altura), cor).save(b, 'PNG')
    return b.getvalue()


def pdf(paginas=2):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument.new()
    for _ in range(paginas):
        doc.new_page(595, 842).close()
    b = io.BytesIO()
    doc.save(b)
    doc.close()
    return b.getvalue()


def docx(paragrafos, tabela):
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    corpo = ''.join(f'<w:p><w:r><w:t>{p}</w:t></w:r></w:p>' for p in paragrafos)
    linhas = ''.join('<w:tr>' + ''.join(f'<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>' for c in linha) + '</w:tr>'
                     for linha in tabela)
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('word/document.xml', f'<?xml version="1.0"?><w:document {w}><w:body>{corpo}<w:tbl>{linhas}</w:tbl>'
                                        '</w:body></w:document>')
    return b.getvalue()


def pptx(slides):
    a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        for i, texto in enumerate(slides, 1):
            z.writestr(f'ppt/slides/slide{i}.xml', f'<?xml version="1.0"?><p:sld {a} xmlns:p="x"><a:p><a:r><a:t>{texto}'
                                                   '</a:t></a:r></a:p></p:sld>')
    return b.getvalue()


def xlsx():
    import openpyxl
    livro = openpyxl.Workbook()
    aba = livro.active
    aba.title = 'Metas zz'
    aba.append(['Loja', 'Meta'])
    aba.append(['Loja zz', 120])
    b = io.BytesIO()
    livro.save(b)
    return b.getvalue()


def video(segundos=4, com_audio=True):
    destino = PASTA / f'video_{segundos}_{int(com_audio)}.mp4'
    cmd = ['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'testsrc=size=320x240:rate=10:duration={segundos}']
    if com_audio:
        cmd += ['-f', 'lavfi', '-i', f'sine=frequency=440:duration={segundos}']
    cmd += ['-pix_fmt', 'yuv420p', '-shortest', str(destino)]
    subprocess.run(cmd, check=True, capture_output=True)
    return destino.read_bytes()


def arquivo(nome, dados, tipo=''):
    return SimpleUploadedFile(nome, dados, content_type=tipo)


ana = User.objects.create(username='zz_anx_ana', email='zz_anx_ana@zz.local', hierarchy='PADRAO', first_name='Ana')
bia = User.objects.create(username='zz_anx_bia', email='zz_anx_bia@zz.local', hierarchy='PADRAO')

print('\n== Tipos aceitos ==')
t('PDF, imagem, vídeo e documentos', [ax.tipo_do_arquivo(n) for n in ('a.PDF', 'b.png', 'c.mov', 'd.docx', 'e.xlsx',
                                                                        'f.csv', 'g.pptx')]
  == ['PDF', 'IMAGEM', 'VIDEO', 'DOCUMENTO', 'DOCUMENTO', 'DOCUMENTO', 'DOCUMENTO'])
t('Word antigo explica como salvar', '.docx' in recusa(ax.tipo_do_arquivo, 'contrato.doc'))
t('foto HEIC do iPhone explica o que fazer', 'JPG' in recusa(ax.tipo_do_arquivo, 'foto.HEIC'))
t('executável não entra', 'não dá para anexar' in recusa(ax.tipo_do_arquivo, 'programa.exe'))
t('o seletor da tela aceita os mesmos tipos', 'image/*' in ax.ACEITOS and 'video/*' in ax.ACEITOS and '.pdf' in ax.ACEITOS
  and '.docx' in ax.ACEITOS and '.xlsx' in ax.ACEITOS)

print('\n== Imagem ==')
img = ax.preparar(ana, arquivo('print da tela.png', png(3000, 2000), 'image/png'))
guardada = Image.open(default_storage.open(img.arquivo.name))
t('vira JPEG de até 1568 px', guardada.format == 'JPEG' and max(guardada.size) == 1568, guardada.size)
t('o nome da pessoa fica', img.nome == 'print da tela.png' and img.tipo == 'IMAGEM' and img.mime == 'image/jpeg')
partes = img.arquivo.name.split('/')
t('o caminho no armazenamento leva um código aleatório (o bucket é público)',
  partes[:2] == ['assistente', 'anexos'] and len(partes[2]) == 32, img.arquivo.name)
t('arquivo que não é imagem de verdade é recusado',
  'não abriu como imagem' in recusa(ax.preparar, ana, arquivo('falsa.png', b'<html>nada</html>', 'image/png')))
t('imagem acima de 10 MB é recusada',
  'limite para imagem é 10,0 MB' in recusa(ax.preparar, ana, arquivo('grande.jpg', b'x' * (10 * 1024 * 1024 + 1))))
t('arquivo vazio é recusado', 'vazio' in recusa(ax.preparar, ana, arquivo('vazio.png', b'')))
b_img = ax.blocos([img])
t('o Claude recebe a imagem (base64 JPEG) com o nome antes',
  b_img[0]['type'] == 'text' and 'print da tela.png' in b_img[0]['text'] and b_img[1]['type'] == 'image'
  and b_img[1]['source']['media_type'] == 'image/jpeg' and len(b_img[1]['source']['data']) > 100)

print('\n== PDF ==')
p = ax.preparar(ana, arquivo('tabela de preços.pdf', pdf(3), 'application/pdf'))
t('PDF guarda as páginas e não precisa de texto', p.tipo == 'PDF' and p.paginas == 3 and p.texto == '' and not p.aviso)
b_pdf = ax.blocos([p])
t('vai inteiro como documento (ele vê tabelas e figuras)', b_pdf[1]['type'] == 'document'
  and b_pdf[1]['source']['media_type'] == 'application/pdf' and b_pdf[1]['title'] == 'tabela de preços.pdf'
  and '3 página(s)' in b_pdf[0]['text'])
t('PDF quebrado ou com senha é recusado',
  'corrompido ou com senha' in recusa(ax.preparar, ana, arquivo('x.pdf', b'%PDF-1.4 lixo')))
grande = ax.preparar(ana, arquivo('manual.pdf', pdf(101)))
t('PDF com mais de 100 páginas vai como texto (e avisa)', grande.paginas == 101 and 'PDF grande' in grande.aviso)
b_grande = ax.blocos([grande])
t('e o Claude recebe texto, não o documento', all(b['type'] == 'text' for b in b_grande)
  and 'sem as imagens' in b_grande[0]['text'])
dois = ax.blocos([p, ax.preparar(ana, arquivo('outro.pdf', pdf(99)))])
t('páginas somadas acima de 100 na mesma mensagem: o que passa vai como texto',
  [b['type'] for b in dois].count('document') == 1, [b['type'] for b in dois])

print('\n== Documentos ==')
AnexoAssistente.objects.filter(user=ana).delete()
d = ax.preparar(ana, arquivo('regras.docx', docx(['Regra zz: troca em 7 dias.', 'Segundo parágrafo.'],
                                                 [['Plano', 'Preço'], ['Controle zz', '59,90']])))
t('Word: parágrafos e tabela (células com |)', 'Regra zz: troca em 7 dias.' in d.texto and 'Plano | Preço' in d.texto
  and 'Controle zz | 59,90' in d.texto, d.texto)
s = ax.preparar(ana, arquivo('apresentação.pptx', pptx(['Abertura zz', 'Resultados zz'])))
t('PowerPoint: texto por slide', '--- Slide 1 ---\nAbertura zz' in s.texto and '--- Slide 2 ---\nResultados zz' in s.texto)
x = ax.preparar(ana, arquivo('metas.xlsx', xlsx()))
t('Excel: cada aba com as linhas', '--- Aba "Metas zz" ---' in x.texto and 'Loja zz;120' in x.texto, x.texto)
c = ax.preparar(ana, arquivo('lista.csv', 'Nome;Cidade\nJoão;Vitória\n'.encode('cp1252')))
t('CSV em ANSI (Excel antigo) lê os acentos', 'João;Vitória' in c.texto)
j = ax.preparar(ana, arquivo('dados.json', b'{"a":1,"b":[1,2]}'))
t('JSON fica legível', '"a": 1' in j.texto)
t('Word corrompido é recusado', 'corrompido' in recusa(ax.preparar, ana, arquivo('ruim.docx', b'PK nada')))
t('documento sem texto é recusado', 'Não achei texto' in recusa(ax.preparar, ana, arquivo('branco.txt', b'   \n ')))
longo = ax.texto_do_documento('longo.txt', ('linha zz\n' * 20000).encode())
t('texto enorme é cortado com aviso', len(longo) < ax.MAX_TEXTO + 200 and 'o arquivo continua' in longo)
b_doc = ax.blocos([d])
t('o Claude recebe o texto do documento com o nome', b_doc[0]['type'] == 'text' and 'regras.docx' in b_doc[0]['text']
  and 'Controle zz | 59,90' in b_doc[0]['text'])

print('\n== Vídeo ==')
AnexoAssistente.objects.filter(user=ana).delete()
t('quadros espalhados: 8 num vídeo de 1 min, 1 num de 1 s', len(ax.instantes_dos_quadros(60)) == 8
  and ax.instantes_dos_quadros(60)[0] == 3.8 and len(ax.instantes_dos_quadros(1)) == 1)
v = ax.preparar(ana, arquivo('loja.mp4', video(4), 'video/mp4'))
t('vídeo de 4 s vira 2 quadros guardados', len(v.quadros) == 2
  and all(default_storage.exists(q['caminho']) for q in v.quadros), v.quadros)
t('a tela mostra o 1º quadro (o vídeo não fica guardado)', v.arquivo.name.endswith('.jpg') and v.mime == 'image/jpeg'
  and Image.open(default_storage.open(v.arquivo.name)).format == 'JPEG')
t('sem a chave da OpenAI avisa que o áudio não foi transcrito', 'falta a chave da OpenAI' in v.aviso and not v.texto)
with override_settings(OPENAI_API_KEY='sk-teste-zz'), \
        mock.patch.object(ax, 'transcrever_audio', return_value='Bom dia, equipe zz.') as whisper:
    v2 = ax.preparar(ana, arquivo('reuniao.mov', video(3), 'video/quicktime'))
t('com a chave, o áudio vem transcrito', v2.texto == 'Bom dia, equipe zz.' and whisper.called and not v2.aviso)
mudo = ax.preparar(ana, arquivo('mudo.mp4', video(2, com_audio=False)))
t('vídeo sem áudio não tenta transcrever nem avisa', not mudo.texto and not mudo.aviso)
t('arquivo que não é vídeo é recusado', 'não abriu como vídeo' in recusa(ax.preparar, ana, arquivo('x.mp4', b'nada')))
b_v = ax.blocos([v2])
t('o Claude recebe os quadros com o momento e a transcrição',
  [b['type'] for b in b_v] == ['text', 'text', 'image', 'text'] and 'Quadro em 0:02' in b_v[1]['text']
  and 'Bom dia, equipe zz.' in b_v[-1]['text'], [b.get('text', b['type'])[:30] for b in b_v])
t('anexo que sumiu do armazenamento avisa em vez de quebrar',
  'não pôde ser lido' in ax.blocos([AnexoAssistente(nome='sumiu.png', tipo='IMAGEM', arquivo='nao/existe.jpg')])[0]['text'])
t('anexo antigo vai só como nome', ax.blocos([img], completo=False)[0]['text'].startswith('[Anexo enviado antes: imagem'))

print('\n== Telas ==')
AnexoAssistente.objects.all().delete()
NS = types.SimpleNamespace
pedidos, roteiro = [], []


class Mensagens:
    def create(self, **kw):
        pedidos.append({**kw, 'messages': list(kw['messages'])})
        return NS(stop_reason='end_turn', content=[NS(type='text', text=roteiro.pop(0) if roteiro else 'Certo.')],
                  usage=NS(input_tokens=10, cache_read_input_tokens=0, output_tokens=5))


cliente = NS(beta=NS(messages=Mensagens()), messages=Mensagens())
ca, cb = Client(), Client()
ca.force_login(ana)
cb.force_login(bia)
for nome in ('default', 'local'):
    caches[nome].clear()
pode = mock.patch.object(claude_client, 'pode_usar', lambda u: u.pk == ana.pk)
pode.start()


def enviar(cliente_http, **corpo):
    with mock.patch.object(claude_client, '_cliente', return_value=(cliente, 'claude-haiku-5-5')), \
            mock.patch.object(ferramentas, 'executar', lambda n, a, u, turno=None: 'ok'):
        r = cliente_http.post('/assistente/enviar/', json.dumps(corpo), content_type='application/json')
    return r.status_code, r.json()


html = ca.get('/assistente/').content.decode()
t('o chat tem o clipe e o seletor com os tipos', 'id="chat-anexar"' in html and 'id="chat-arquivo"' in html
  and 'accept="image/*,video/*,.pdf,' in html)
r = ca.post('/assistente/anexos/', {'arquivo': arquivo('foto zz.png', png(), 'image/png')})
d = r.json().get('anexo') or {}
t('subir a imagem devolve o id, o tamanho e a miniatura', r.status_code == 200 and d.get('id') and d.get('miniatura')
  and d.get('tipo') == 'IMAGEM' and d.get('icone') == 'fa-image', r.content[:200])
id_img = d.get('id')
r = ca.post('/assistente/anexos/', {'arquivo': arquivo('virus.exe', b'MZ')})
t('tipo não aceito volta com a explicação', r.status_code == 400 and 'não dá para anexar' in r.json()['erro'])
t('quem não tem o Assistente Claude não sobe arquivo',
  cb.post('/assistente/anexos/', {'arquivo': arquivo('a.png', png())}).status_code == 400)
t('o dono abre o arquivo', ca.get(f'/assistente/anexos/{id_img}/')['Content-Type'] == 'image/jpeg')
t('outra pessoa não abre', cb.get(f'/assistente/anexos/{id_img}/').status_code == 404)

pedidos.clear()
roteiro[:] = ['**É um print azul.**']
st, corpo = enviar(ca, mensagem='', anexos=[id_img])
ultima = pedidos[-1]['messages'][-1]['content'] if pedidos else []
t('mensagem só com o anexo é aceita', st == 200 and corpo.get('resposta') == '**É um print azul.**', corpo)
t('o Claude recebe a imagem antes do texto', [b['type'] for b in ultima][:3] == ['text', 'image', 'text']
  and ultima[2]['text'] == 'Veja o que eu anexei.', [b['type'] for b in ultima])
fala = AssistenteMensagem.objects.filter(user=ana, papel='user').last()
t('o anexo fica preso à fala da pessoa', list(fala.anexos.values_list('pk', flat=True)) == [id_img] and fala.conteudo == '')
st, corpo = enviar(ca, mensagem='de novo', anexos=[id_img])
t('anexo já enviado não vai em outra mensagem', st == 400 and 'não está mais disponível' in corpo['erro'])
id_doc = ca.post('/assistente/anexos/', {'arquivo': arquivo('regras.docx', docx(['Regra zz'], [['a', 'b']]))}).json()['anexo']['id']
st, corpo = enviar(cb, mensagem='oi', anexos=[id_doc])
t('anexo de outra pessoa não serve', st == 400)
st, corpo = enviar(ca, mensagem='oi', anexos=[1, 2, 3, 4, 5, 6])
t('mais de 5 anexos é recusado', st == 400 and 'Até 5' in corpo['erro'])
st, corpo = enviar(ca, mensagem='oi', anexos=['1'])
t('id que não é número é recusado', st == 400)

pedidos.clear()
st, corpo = enviar(ca, mensagem='e qual a cor?')
hist = pedidos[-1]['messages']
t('a pergunta seguinte ainda leva a imagem (dá para perguntar de novo)',
  any(isinstance(m['content'], list) and any(b.get('type') == 'image' for b in m['content']) for m in hist[:-1]))
for i in range(3):
    enviar(ca, mensagem=f'outra pergunta {i}')
pedidos.clear()
enviar(ca, mensagem='e agora?')
hist = pedidos[-1]['messages']
com_imagem = any(isinstance(m['content'], list) and any(b.get('type') == 'image' for b in m['content']) for m in hist)
nota = [b['text'] for m in hist if isinstance(m['content'], list) for b in m['content']
        if b.get('type') == 'text' and 'enviado antes' in b.get('text', '')]
t('depois de algumas perguntas a imagem sai e fica só o nome', not com_imagem and nota and 'foto zz.png' in nota[0],
  [type(m['content']).__name__ for m in hist])

html = ca.get('/assistente/').content.decode()
t('o histórico mostra o anexo na bolha da pessoa', 'class="ast-anexo-msg"' in html and 'foto zz.png' in html
  and f'/assistente/anexos/{id_img}/' in html)
t('a bolha não ganha espaço sobrando (pre-wrap)', 'whitespace-pre-wrap bg-primary text-white"><div class="ast-anexos-msg">' in html)

pend = AnexoAssistente.objects.get(pk=id_doc)
t('tirar o anexo antes de enviar apaga o arquivo',
  ca.post(f'/assistente/anexos/{id_doc}/remover/').status_code == 200 and not default_storage.exists(pend.arquivo.name)
  and not AnexoAssistente.objects.filter(pk=id_doc).exists())
t('anexo já enviado não é tirado por ali', ca.post(f'/assistente/anexos/{id_img}/remover/').status_code == 404)

velho = ax.preparar(ana, arquivo('esquecido.png', png()))
AnexoAssistente.objects.filter(pk=velho.pk).update(criado_em=timezone.now() - timedelta(hours=25))
ax.preparar(ana, arquivo('novo.png', png()))
t('anexo escolhido e nunca enviado some depois de 24 h', not AnexoAssistente.objects.filter(pk=velho.pk).exists()
  and not default_storage.exists(velho.arquivo.name))
for i in range(ax.MAX_PENDENTES):
    try:
        ax.preparar(ana, arquivo(f'p{i}.png', png()))
    except ax.AnexoRecusado:
        break
t('no máximo 10 esperando envio', 'muitos anexos' in recusa(ax.preparar, ana, arquivo('mais.png', png())))

caminhos = [a.arquivo.name for a in AnexoAssistente.objects.filter(user=ana)]
ca.post('/assistente/limpar/')
t('Limpar a conversa apaga os anexos e os arquivos', not AnexoAssistente.objects.filter(user=ana).exists()
  and not any(default_storage.exists(c) for c in caminhos))
pode.stop()

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
