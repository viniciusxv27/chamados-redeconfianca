"""Anexos do chat do /assistente (21/12/2026): imagem, PDF, documento e vídeo.

Fluxo: a pessoa escolhe o arquivo → ``POST /assistente/anexos/`` (um por vez, a tela mostra o andamento) →
``preparar`` confere tipo e tamanho, guarda e já deixa pronto o que o Claude vai ler → o id volta para a tela →
``enviar`` recebe os ids junto com a mensagem, prende os anexos à fala e monta os blocos (``blocos``).

O que o Claude recebe de cada um:
* imagem: a própria imagem, em JPEG de até 1568 px (o tamanho que ele enxerga inteiro);
* PDF: o PDF inteiro (texto e páginas, ele vê tabelas e figuras) até 100 páginas na mensagem e 15 MB por arquivo;
  acima disso, o texto tirado do PDF;
* Word (.docx), PowerPoint (.pptx), Excel (.xlsx), CSV, TXT, Markdown e JSON: o texto (ou a tabela) do arquivo;
* vídeo: até 8 quadros espalhados pelo vídeo (com o segundo de cada) e, com a chave da OpenAI configurada no
  portal, o áudio transcrito (até 15 min). O vídeo em si não fica guardado: só os quadros e a transcrição.

Os anexos da última fala com anexo continuam na conversa por mais duas perguntas (dá para perguntar de novo sobre o
mesmo arquivo); depois disso vão só como nome. Anexo que não foi enviado some em 24 h; "Limpar conversa" apaga tudo.
"""
import base64
import io
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile
from datetime import timedelta
from xml.etree import ElementTree

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone

from .models import AnexoAssistente

logger = logging.getLogger(__name__)

MB = 1024 * 1024
MAX_POR_MENSAGEM = 5
MAX_PENDENTES = 10                  # escolhidos e ainda não enviados, por pessoa
LIMITE = {AnexoAssistente.IMAGEM: 10 * MB, AnexoAssistente.PDF: 25 * MB,
          AnexoAssistente.DOCUMENTO: 25 * MB, AnexoAssistente.VIDEO: 100 * MB}
LADO_IMAGEM = 1568
PDF_INTEIRO = 15 * MB               # PDF maior que isso vai como texto
PAGINAS_NA_MENSAGEM = 100           # limite de páginas de PDF inteiro numa chamada
ORCAMENTO = 22 * MB                 # bytes (antes do base64) de PDF + imagem numa chamada (o teto da API é 32 MB)
MAX_TEXTO = 60_000                  # caracteres por documento
MAX_LINHAS_PLANILHA = 2_000
QUADROS = 8
LADO_QUADRO = 768
AUDIO_MAX_S = 15 * 60
FALAS_COM_ANEXO = 6                 # o anexo segue inteiro nas próximas perguntas enquanto estiver nas últimas 6 falas

EXT_IMAGEM = {'jpg', 'jpeg', 'png', 'webp', 'gif', 'bmp'}
EXT_DOCUMENTO = {'docx', 'pptx', 'xlsx', 'xlsm', 'csv', 'txt', 'md', 'json', 'tsv'}
EXT_VIDEO = {'mp4', 'mov', 'm4v', 'webm', 'mkv', 'avi', '3gp', 'mpeg', 'mpg'}
ACEITOS = ('image/*,video/*,.pdf,' + ','.join(f'.{e}' for e in sorted(EXT_DOCUMENTO)))
ANTIGOS = {'doc': 'Salve como .docx (Word) e anexe de novo.', 'xls': 'Salve como .xlsx (Excel) e anexe de novo.',
           'ppt': 'Salve como .pptx (PowerPoint) e anexe de novo.',
           'heic': 'Mande em JPG ou PNG (no iPhone: Ajustes > Câmera > Formatos > Mais Compatível).',
           'heif': 'Mande em JPG ou PNG (no iPhone: Ajustes > Câmera > Formatos > Mais Compatível).'}


class AnexoRecusado(Exception):
    """O arquivo não serve (tipo, tamanho ou não abriu). A mensagem vai para a pessoa."""


def _ext(nome):
    return nome.rsplit('.', 1)[-1].lower() if '.' in nome else ''


def tipo_do_arquivo(nome, mime=''):
    ext, mime = _ext(nome), (mime or '').lower()
    if ext in ANTIGOS:
        raise AnexoRecusado(f'"{nome}": {ANTIGOS[ext]}')
    if ext == 'pdf':
        return AnexoAssistente.PDF
    if ext in EXT_IMAGEM:
        return AnexoAssistente.IMAGEM
    if ext in EXT_VIDEO or (mime.startswith('video/') and not ext):
        return AnexoAssistente.VIDEO
    if ext in EXT_DOCUMENTO:
        return AnexoAssistente.DOCUMENTO
    if mime.startswith('image/') and not ext:
        return AnexoAssistente.IMAGEM
    raise AnexoRecusado(f'"{nome}": esse tipo de arquivo não dá para anexar. Use imagem, vídeo, PDF, Word, '
                        'Excel, PowerPoint, CSV ou texto.')


def tamanho_legivel(n):
    return f'{n / MB:.1f} MB'.replace('.', ',') if n >= MB else f'{max(1, round(n / 1024))} KB'


# ---------------------------------------------------------------------------
# Leitura de cada tipo
# ---------------------------------------------------------------------------
def imagem_reduzida(dados, lado=LADO_IMAGEM, qualidade=85):
    """JPEG de até ``lado`` px no lado maior, sem metadados (None se não abrir como imagem)."""
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(dados))
        img.seek(0)
        img.load()
        img = ImageOps.exif_transpose(img)
        if img.mode in ('RGBA', 'LA', 'P', 'PA'):
            img = img.convert('RGBA')
            fundo = Image.new('RGB', img.size, (255, 255, 255))
            fundo.paste(img, mask=img.split()[-1])
            img = fundo
        img = img.convert('RGB')
        img.thumbnail((lado, lado))
        saida = io.BytesIO()
        img.save(saida, 'JPEG', quality=qualidade, optimize=True)
        return saida.getvalue()
    except Exception as exc:  # noqa: BLE001 — não é imagem (ou está quebrada)
        logger.info('Anexo do assistente: imagem não abriu: %s', exc)
        return None


def paginas_do_pdf(dados):
    """Quantas páginas (None se não abrir: quebrado ou com senha)."""
    if not dados or not dados[:5].startswith(b'%PDF'):
        return None
    try:
        import pypdfium2
        pdf = pypdfium2.PdfDocument(dados)
    except Exception:  # noqa: BLE001
        return None
    try:
        return len(pdf)
    finally:
        pdf.close()


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'


def _paragrafo_word(p):
    partes = []
    for e in p.iter():
        if e.tag == W + 't':
            partes.append(e.text or '')
        elif e.tag == W + 'tab':
            partes.append('\t')
        elif e.tag in (W + 'br', W + 'cr'):
            partes.append('\n')
    return ''.join(partes).strip()


def _texto_docx(dados):
    """Parágrafos e tabelas (células separadas por |) do Word, na ordem do documento."""
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        raiz = ElementTree.fromstring(z.read('word/document.xml'))
    linhas = []

    def percorrer(elem):
        for filho in elem:
            if filho.tag == W + 'p':
                texto = _paragrafo_word(filho)
                if texto:
                    linhas.append(texto)
            elif filho.tag == W + 'tbl':
                for tr in filho.findall(W + 'tr'):
                    celulas = [' '.join(filter(None, (_paragrafo_word(p) for p in tc.iter(W + 'p'))))
                               for tc in tr.findall(W + 'tc')]
                    if any(celulas):
                        linhas.append(' | '.join(celulas))
            elif filho.tag == W + 'sdt':
                conteudo = filho.find(W + 'sdtContent')
                if conteudo is not None:
                    percorrer(conteudo)

    corpo = raiz.find(W + 'body')
    percorrer(corpo if corpo is not None else raiz)
    return '\n'.join(linhas)


def _texto_pptx(dados):
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        slides = sorted((n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)),
                        key=lambda n: int(re.search(r'(\d+)', n.rsplit('/', 1)[-1]).group(1)))
        partes = []
        for i, nome in enumerate(slides, 1):
            raiz = ElementTree.fromstring(z.read(nome))
            linhas = [t for t in (''.join(x.text or '' for x in p.iter(A + 't')).strip() for p in raiz.iter(A + 'p')) if t]
            if linhas:
                partes.append(f'--- Slide {i} ---\n' + '\n'.join(linhas))
    return '\n\n'.join(partes)


def _texto_xlsx(dados):
    import openpyxl
    livro = openpyxl.load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
    try:
        partes = []
        for aba in livro.worksheets:
            linhas = []
            for linha in aba.iter_rows(values_only=True):
                valores = ['' if v is None else str(v).strip() for v in linha[:60]]
                while valores and not valores[-1]:
                    valores.pop()
                if any(valores):
                    linhas.append(';'.join(valores))
                if len(linhas) >= MAX_LINHAS_PLANILHA:
                    linhas.append(f'(… a aba tem mais linhas; foram lidas as primeiras {MAX_LINHAS_PLANILHA})')
                    break
            if linhas:
                partes.append(f'--- Aba "{aba.title}" ---\n' + '\n'.join(linhas))
        return '\n\n'.join(partes)
    finally:
        livro.close()


def _texto_simples(dados):
    for codificacao in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return dados.decode(codificacao)
        except UnicodeDecodeError:
            continue
    return ''


def texto_do_documento(nome, dados):
    ext = _ext(nome)
    try:
        if ext == 'docx':
            texto = _texto_docx(dados)
        elif ext == 'pptx':
            texto = _texto_pptx(dados)
        elif ext in ('xlsx', 'xlsm'):
            texto = _texto_xlsx(dados)
        else:
            texto = _texto_simples(dados)
            if ext == 'json':
                try:
                    texto = json.dumps(json.loads(texto), ensure_ascii=False, indent=1)
                except ValueError:
                    pass
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise AnexoRecusado(f'"{nome}" não abriu (o arquivo parece estar corrompido).') from exc
    except Exception as exc:  # noqa: BLE001
        logger.info('Anexo do assistente: documento %s não abriu: %s', nome, exc)
        raise AnexoRecusado(f'"{nome}" não abriu.') from exc
    texto = re.sub(r'[ \t]+\n', '\n', texto.replace('\r\n', '\n')).strip()
    if len(texto) > MAX_TEXTO:
        texto = texto[:MAX_TEXTO] + f'\n\n(… o arquivo continua; foram lidos os primeiros {MAX_TEXTO} caracteres)'
    return texto


# ---------------------------------------------------------------------------
# Vídeo: quadros com o ffmpeg e o áudio pelo Whisper (o mesmo da transcrição de reuniões)
# ---------------------------------------------------------------------------
def _ffmpeg():
    return shutil.which('ffmpeg'), shutil.which('ffprobe')


def _sondar(caminho, ffprobe):
    saida = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration:stream=codec_type',
                            '-of', 'json', caminho], capture_output=True, timeout=60, check=True)
    info = json.loads(saida.stdout or b'{}')
    duracao = float((info.get('format') or {}).get('duration') or 0)
    tipos = {s.get('codec_type') for s in info.get('streams') or []}
    return duracao, 'video' in tipos, 'audio' in tipos


def instantes_dos_quadros(duracao, quantos=QUADROS):
    """Segundos espalhados pelo vídeo (o meio de cada pedaço), no máximo um a cada 2 s."""
    if duracao <= 0:
        return [0.0]
    quantos = max(1, min(quantos, int(duracao // 2) or 1))
    return [round((i + 0.5) * duracao / quantos, 1) for i in range(quantos)]


def _quadro(ffmpeg, caminho, segundo, pasta, i):
    destino = os.path.join(pasta, f'q{i:02d}.jpg')
    subprocess.run([ffmpeg, '-y', '-v', 'error', '-ss', str(segundo), '-i', caminho, '-frames:v', '1',
                    '-vf', f"scale='min({LADO_QUADRO},iw)':-2", '-q:v', '4', destino],
                   capture_output=True, timeout=60, check=True)
    with open(destino, 'rb') as f:
        return f.read()


def transcrever_audio(ffmpeg, caminho, pasta):
    """O áudio (até 15 min) em texto pelo Whisper; '' sem a chave da OpenAI."""
    chave = getattr(settings, 'OPENAI_API_KEY', '') or ''
    if not chave:
        return ''
    mp3 = os.path.join(pasta, 'audio.mp3')
    subprocess.run([ffmpeg, '-y', '-v', 'error', '-i', caminho, '-t', str(AUDIO_MAX_S), '-vn', '-acodec', 'libmp3lame',
                    '-ab', '64k', '-ar', '16000', '-ac', '1', mp3], capture_output=True, timeout=300, check=True)
    import openai
    cliente = openai.OpenAI(api_key=chave, timeout=300, max_retries=2)
    with open(mp3, 'rb') as audio:
        resposta = cliente.audio.transcriptions.create(model='whisper-1', file=audio, language='pt',
                                                       response_format='text')
    texto = resposta if isinstance(resposta, str) else getattr(resposta, 'text', '')
    return (texto or '').strip()


def _ler_video(anexo, caminho):
    ffmpeg, ffprobe = _ffmpeg()
    if not ffmpeg or not ffprobe:
        raise AnexoRecusado('O servidor não tem como abrir vídeos agora. Mande uma imagem (print) da parte que importa.')
    with tempfile.TemporaryDirectory(prefix='rc-anexo-') as pasta:
        try:
            duracao, tem_video, tem_audio = _sondar(caminho, ffprobe)
        except Exception as exc:  # noqa: BLE001
            raise AnexoRecusado(f'"{anexo.nome}" não abriu como vídeo.') from exc
        if not tem_video:
            raise AnexoRecusado(f'"{anexo.nome}" não tem imagem de vídeo.')
        quadros, poster = [], None
        for i, segundo in enumerate(instantes_dos_quadros(duracao)):
            try:
                dados = _quadro(ffmpeg, caminho, segundo, pasta, i)
            except Exception as exc:  # noqa: BLE001 — um quadro que não sai não derruba os outros
                logger.info('Anexo do assistente: quadro %s s de %s falhou: %s', segundo, anexo.nome, exc)
                continue
            poster = poster or dados
            quadros.append({'caminho': default_storage.save(f'assistente/anexos/quadros/{secrets.token_hex(16)}/q{i}.jpg',
                                                            ContentFile(dados)), 'segundo': segundo})
        if not quadros:
            raise AnexoRecusado(f'"{anexo.nome}": não consegui tirar imagens desse vídeo.')
        avisos = []
        if tem_audio:
            try:
                anexo.texto = transcrever_audio(ffmpeg, caminho, pasta)
                if not anexo.texto and not getattr(settings, 'OPENAI_API_KEY', ''):
                    avisos.append('o áudio não foi transcrito (falta a chave da OpenAI no portal)')
                elif duracao > AUDIO_MAX_S:
                    avisos.append(f'o áudio foi transcrito só nos primeiros {AUDIO_MAX_S // 60} min')
            except Exception as exc:  # noqa: BLE001 — sem o áudio, os quadros ainda servem
                logger.warning('Anexo do assistente: transcrição de %s falhou: %s', anexo.nome, exc)
                avisos.append('o áudio não foi transcrito (falhou agora)')
    anexo.duracao, anexo.quadros = duracao, quadros
    anexo.aviso = ('Vídeo: ' + '; '.join(avisos) + '.') if avisos else ''
    return poster


# ---------------------------------------------------------------------------
# Preparar (na subida) e montar (no envio)
# ---------------------------------------------------------------------------
def limpar_esquecidos(user):
    """Anexo escolhido e nunca enviado, depois de 24 h."""
    for anexo in AnexoAssistente.objects.filter(user=user, mensagem__isnull=True,
                                                criado_em__lt=timezone.now() - timedelta(hours=24)):
        apagar(anexo)


def apagar(anexo):
    caminhos = [anexo.arquivo.name] + [q.get('caminho') for q in anexo.quadros or [] if isinstance(q, dict)]
    for caminho in filter(None, caminhos):
        try:
            default_storage.delete(caminho)
        except Exception as exc:  # noqa: BLE001
            logger.warning('Anexo do assistente: não apaguei %s: %s', caminho, exc)
    anexo.delete()


def apagar_da_pessoa(user):
    for anexo in AnexoAssistente.objects.filter(user=user):
        apagar(anexo)


def preparar(user, enviado):
    """Confere, guarda e deixa pronto o que o Claude vai ler. Levanta AnexoRecusado com a explicação."""
    nome = os.path.basename(getattr(enviado, 'name', '') or 'arquivo')[:200] or 'arquivo'
    tipo = tipo_do_arquivo(nome, getattr(enviado, 'content_type', ''))
    tamanho = int(getattr(enviado, 'size', 0) or 0)
    if not tamanho:
        raise AnexoRecusado(f'"{nome}" está vazio.')
    if tamanho > LIMITE[tipo]:
        rotulo = dict(AnexoAssistente.TIPOS)[tipo].lower()
        raise AnexoRecusado(f'"{nome}" tem {tamanho_legivel(tamanho)}; o limite para {rotulo} é '
                            f'{tamanho_legivel(LIMITE[tipo])}.')
    limpar_esquecidos(user)
    if AnexoAssistente.objects.filter(user=user, mensagem__isnull=True).count() >= MAX_PENDENTES:
        raise AnexoRecusado('Você já tem muitos anexos esperando envio. Envie a mensagem ou tire alguns.')

    anexo = AnexoAssistente(user=user, nome=nome, tipo=tipo, tamanho=tamanho,
                            mime=(getattr(enviado, 'content_type', '') or '')[:120])
    base = os.path.splitext(nome)[0][:80] or 'anexo'
    if tipo == AnexoAssistente.VIDEO:
        caminho_temp = getattr(enviado, 'temporary_file_path', None)
        if caminho_temp:
            poster = _ler_video(anexo, caminho_temp())
        else:
            with tempfile.NamedTemporaryFile(suffix='.' + (_ext(nome) or 'mp4')) as temp:
                for pedaco in enviado.chunks():
                    temp.write(pedaco)
                temp.flush()
                poster = _ler_video(anexo, temp.name)
        anexo.mime = 'image/jpeg'
        anexo.arquivo.save(f'{secrets.token_hex(16)}/{base}.jpg', ContentFile(poster), save=False)
    else:
        dados = enviado.read()
        if tipo == AnexoAssistente.IMAGEM:
            jpeg = imagem_reduzida(dados)
            if not jpeg:
                raise AnexoRecusado(f'"{nome}" não abriu como imagem. Use JPG, PNG ou WEBP.')
            anexo.mime = 'image/jpeg'
            anexo.arquivo.save(f'{secrets.token_hex(16)}/{base}.jpg', ContentFile(jpeg), save=False)
        elif tipo == AnexoAssistente.PDF:
            paginas = paginas_do_pdf(dados)
            if not paginas:
                raise AnexoRecusado(f'"{nome}" não abriu (PDF corrompido ou com senha).')
            anexo.paginas = paginas
            if paginas > PAGINAS_NA_MENSAGEM or tamanho > PDF_INTEIRO:
                from .conteudos_vivo import texto_do_pdf
                anexo.texto = texto_do_pdf(dados)[:MAX_TEXTO * 3]
                anexo.aviso = (f'PDF grande ({paginas} páginas): vai só o texto dele, sem as imagens.'
                               if anexo.texto else f'PDF grande ({paginas} páginas) e sem texto para ler: '
                               'mande as páginas que importam.')
            anexo.mime = 'application/pdf'
            anexo.arquivo.save(f'{secrets.token_hex(16)}/{nome}', ContentFile(dados), save=False)
        else:
            anexo.texto = texto_do_documento(nome, dados)
            if not anexo.texto:
                raise AnexoRecusado(f'Não achei texto em "{nome}".')
            anexo.arquivo.save(f'{secrets.token_hex(16)}/{nome}', ContentFile(dados), save=False)
    anexo.save()
    return anexo


def _ler_arquivo(caminho):
    with default_storage.open(caminho, 'rb') as f:
        return f.read()


def _b64(dados):
    return base64.standard_b64encode(dados).decode('ascii')


def _minutos(segundos):
    segundos = int(round(segundos or 0))
    return f'{segundos // 60}:{segundos % 60:02d}'


def blocos(anexos, completo=True):
    """Os blocos de conteúdo dos anexos (antes do texto da pergunta, como a API recomenda)."""
    saida, orcamento, paginas = [], ORCAMENTO, PAGINAS_NA_MENSAGEM
    for n, anexo in enumerate(anexos, 1):
        rotulo = f'Anexo {n}' if len(anexos) > 1 else 'Anexo'
        if not completo:
            saida.append({'type': 'text', 'text': f'[{rotulo} enviado antes: {anexo.get_tipo_display().lower()} '
                                                  f'"{anexo.nome}" — já foi visto nesta conversa]'})
            continue
        try:
            if anexo.tipo == AnexoAssistente.IMAGEM:
                dados = _ler_arquivo(anexo.arquivo.name)
                orcamento -= len(dados)
                saida += [{'type': 'text', 'text': f'[{rotulo}: imagem "{anexo.nome}"]'},
                          {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': _b64(dados)}}]
            elif anexo.tipo == AnexoAssistente.PDF:
                inteiro = not anexo.texto and (anexo.paginas or 0) <= paginas and anexo.tamanho <= orcamento
                if inteiro:
                    dados = _ler_arquivo(anexo.arquivo.name)
                    orcamento -= len(dados)
                    paginas -= anexo.paginas or 0
                    saida += [{'type': 'text', 'text': f'[{rotulo}: PDF "{anexo.nome}", {anexo.paginas} página(s)]'},
                              {'type': 'document', 'title': anexo.nome[:200],
                               'source': {'type': 'base64', 'media_type': 'application/pdf', 'data': _b64(dados)}}]
                else:
                    texto = anexo.texto
                    if not texto:
                        from .conteudos_vivo import texto_do_pdf
                        texto = texto_do_pdf(_ler_arquivo(anexo.arquivo.name))[:MAX_TEXTO * 3]
                    saida.append({'type': 'text', 'text': f'[{rotulo}: PDF "{anexo.nome}", {anexo.paginas} página(s) — '
                                                          f'segue o texto tirado dele, sem as imagens]\n'
                                                          f'{texto or "(o PDF não tem texto: é imagem escaneada)"}'})
            elif anexo.tipo == AnexoAssistente.DOCUMENTO:
                saida.append({'type': 'text', 'text': f'[{rotulo}: arquivo "{anexo.nome}" — conteúdo]\n{anexo.texto}'})
            else:
                quadros = [q for q in anexo.quadros or [] if isinstance(q, dict) and q.get('caminho')]
                saida.append({'type': 'text', 'text': f'[{rotulo}: vídeo "{anexo.nome}", {_minutos(anexo.duracao)} — '
                                                      f'{len(quadros)} quadro(s) em ordem, com o momento de cada]'})
                for q in quadros:
                    dados = _ler_arquivo(q['caminho'])
                    orcamento -= len(dados)
                    saida += [{'type': 'text', 'text': f'Quadro em {_minutos(q.get("segundo"))}'},
                              {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                                           'data': _b64(dados)}}]
                saida.append({'type': 'text', 'text': f'Áudio do vídeo transcrito:\n{anexo.texto}' if anexo.texto
                              else 'Áudio do vídeo: não transcrito (sem fala, sem áudio ou sem transcrição).'})
        except Exception as exc:  # noqa: BLE001 — sumiu do armazenamento: o Claude sabe que faltou
            logger.warning('Anexo do assistente %s não foi lido: %s', anexo.pk, exc)
            saida.append({'type': 'text', 'text': f'[{rotulo}: "{anexo.nome}" não pôde ser lido agora]'})
    return saida


def nota(anexos):
    """O registro em texto dos anexos (no histórico e na tela)."""
    return ', '.join(f'{a.get_tipo_display().lower()} "{a.nome}"' for a in anexos)


def para_tela(anexo):
    from django.urls import reverse
    return {'id': anexo.pk, 'nome': anexo.nome, 'tipo': anexo.tipo, 'tipo_rotulo': anexo.get_tipo_display(),
            'tamanho': tamanho_legivel(anexo.tamanho), 'aviso': anexo.aviso, 'icone': anexo.icone,
            'url': reverse('assistente:anexo', args=[anexo.pk]),
            'miniatura': anexo.tipo in (AnexoAssistente.IMAGEM, AnexoAssistente.VIDEO)}
