"""Espelho do Conteúdos Vivo e do Trade Marketing em /assistente/novidades/ (21/12/2026).

Pedido: "a ideia é tornar a aba "Novidades" o espelho do conteudos, trazendo tudo, imagem, textos datas e etc... pode
trazer tudo".

* ``limpar_html`` guarda a matéria em HTML só com o que é texto e estrutura (parágrafo, negrito, lista, tabela, link,
  imagem): sem script, estilo, evento nem iframe; link sem token; a imagem vira ``data-midia="<sha>"`` (a cópia
  guardada pelo robô) e o anexo guardado vira ``data-anexo="<sha>"``. A tela troca essas marcas pelos endereços do
  portal (``para_tela``), que só entregam o arquivo a quem pode ver o conteúdo.
* ``guardar_arquivo`` guarda anexos e arquivos do Trade pelo conteúdo (o mesmo arquivo nunca sobe duas vezes).
"""
import hashlib
import html as html_mod
import io
import logging
import re
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

logger = logging.getLogger(__name__)

VERSAO = 1                       # extra['espelho'] == VERSAO: a matéria está inteira (texto, imagens e anexos)
PASTA_ARQUIVOS = 'assistente/robo/arquivos/'
MAX_HTML = 400_000
MAX_NOMES_ZIP = 200
MAX_IMAGENS_ZIP = 12
MAX_IMAGEM_ZIP = 6 * 1024 * 1024

PERMITIDAS = {'p', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'ul', 'ol', 'li', 'h2', 'h3', 'h4', 'blockquote', 'table',
              'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption', 'a', 'img', 'hr', 'sub', 'sup', 'small',
              'figure', 'figcaption', 'div', 'span', 'mark', 'pre', 'code'}
RENOMEAR = {'h1': 'h2', 'h5': 'h4', 'h6': 'h4', 'strike': 's', 'del': 's', 'ins': 'u', 'section': 'div',
            'article': 'div', 'header': 'div', 'footer': 'div', 'center': 'div', 'main': 'div', 'aside': 'div'}
FORA = {'script', 'style', 'noscript', 'head', 'title', 'template', 'svg', 'math', 'object', 'embed', 'form',
        'button', 'select', 'textarea', 'iframe', 'video', 'audio', 'canvas', 'map', 'frameset', 'frame', 'applet'}
VAZIAS = {'br', 'hr', 'img'}
FORA_VAZIAS = {'embed', 'frame'}           # sem fechamento: não abrem um trecho fora
VIDEOS = ('youtube.com', 'youtube-nocookie.com', 'youtu.be', 'vimeo.com')
_SHA = re.compile(r'[0-9a-f]{40}')
_ROTA_MATERIA = re.compile(r'#/(?:categoria/)?([\w-]+/post/[\w-]+)')   # o portal usa as duas formas

TIPOS = (('pdf', ('pdf',)), ('imagem', ('png', 'jpg', 'jpeg', 'webp', 'gif')), ('apresentacao', ('pptx', 'ppt')),
         ('documento', ('docx', 'doc', 'txt', 'rtf')), ('planilha', ('xlsx', 'xlsm', 'xls', 'csv')),
         ('zip', ('zip',)), ('video', ('mp4', 'mov', 'webm')))
MIME = {'pdf': 'application/pdf', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp',
        'gif': 'image/gif', 'zip': 'application/zip', 'mp4': 'video/mp4', 'webm': 'video/webm',
        'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
        'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'csv': 'text/csv',
        'txt': 'text/plain'}
ICONES = {'pdf': 'fa-file-pdf', 'imagem': 'fa-file-image', 'apresentacao': 'fa-file-powerpoint',
          'documento': 'fa-file-word', 'planilha': 'fa-file-excel', 'zip': 'fa-file-zipper', 'video': 'fa-file-video'}


# ---------------------------------------------------------------------------
# HTML limpo
# ---------------------------------------------------------------------------
def _sem_token(url):
    from .conteudos_vivo import sem_token
    return sem_token(url)


def endereco_absoluto(valor, base=''):
    """O endereço http(s) absoluto ('' para javascript:, data:, vazio...)."""
    valor = (valor or '').strip()
    if not valor or valor.startswith(('#', 'data:')):
        return ''
    if valor.startswith('//'):
        valor = 'https:' + valor
    elif not re.match(r'^[a-z][a-z0-9+.-]*:', valor, re.IGNORECASE):
        valor = urljoin(base or 'https://invalido.invalid/', valor)
        if 'invalido.invalid' in valor:
            return ''
    return valor if urlsplit(valor).scheme in ('http', 'https') else ''


# Blocos que saem inteiros quando falam de fator (para quem não é SUPERADMIN). A linha da tabela (tr) é o bloco, não a
# célula: célula fora deixaria o número solto na do lado.
BLOCOS = {'p', 'li', 'h2', 'h3', 'h4', 'blockquote', 'tr', 'caption', 'figcaption', 'pre', 'div', 'figure'}


class _Limpeza(HTMLParser):
    def __init__(self, base, imagem, anexo, filtro, bloquear=None):
        super().__init__(convert_charrefs=True)
        self.base, self.imagem, self.anexo, self.filtro, self.bloquear = base, imagem, anexo, filtro, bloquear
        self.abertas, self._fora = [], []
        self.pilha = [{'partes': [], 'textos': []}]     # o documento e os blocos ainda abertos (quando há bloqueio)

    # -- auxiliares
    def _escrever(self, trecho, texto=''):
        self.pilha[-1]['partes'].append(trecho)
        if texto:
            self.pilha[-1]['textos'].append(texto)

    def _abrir(self, tag, atributos=''):
        bloco = bool(self.bloquear) and tag in BLOCOS
        if bloco:
            self.pilha.append({'partes': [], 'textos': []})
        self._escrever(f'<{tag}{atributos}>')
        if tag not in VAZIAS:
            self.abertas.append((tag, bloco))

    def _fechar(self, tag, bloco):
        self._escrever(f'</{tag}>')
        if not bloco:
            return
        feito = self.pilha.pop()
        texto = ''.join(feito['textos'])                 # "fa<b>tor</b>" é uma palavra só
        if self.bloquear(texto):
            return                                       # o bloco sai inteiro (com o que tem dentro)
        self.pilha[-1]['partes'].extend(feito['partes'])
        self.pilha[-1]['textos'].append(f' {texto} ')

    def _link_de_video(self, alvo):
        endereco = endereco_absoluto(alvo, self.base)
        if not endereco:
            return
        host = urlsplit(endereco).netloc.lower()
        if not any(host == v or host.endswith('.' + v) for v in VIDEOS) and not urlsplit(endereco).path.lower() \
                .endswith(('.mp4', '.webm', '.mov')):
            return
        self._escrever(f'<p class="nv-video"><a href="{html_mod.escape(_sem_token(endereco))}" target="_blank" '
                       f'rel="noopener noreferrer">&#9654; Assistir ao vídeo</a></p>')

    # -- o parser
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._fora:
            if tag in FORA and tag not in FORA_VAZIAS:
                self._fora.append(tag)
            return
        if tag in ('iframe', 'video', 'embed', 'source'):
            self._link_de_video(attrs.get('src') or '')
        if tag in FORA:
            if tag not in FORA_VAZIAS:
                self._fora.append(tag)
            return
        tag = RENOMEAR.get(tag, tag)
        if tag not in PERMITIDAS:
            return
        extra = ''
        if tag == 'a':
            href = attrs.get('href') or ''
            rota = _ROTA_MATERIA.search(href) if self.base and href.startswith(self.base.split('#')[0]) else None
            marca_anexo, marca_materia = attrs.get('data-anexo') or '', attrs.get('data-materia') or ''
            if href == '#' and _SHA.fullmatch(marca_anexo):            # já limpo (a tela limpa de novo)
                extra = f' href="#" data-anexo="{marca_anexo}"'
            elif href == '#' and re.fullmatch(r'[\w-]+/post/[\w-]+', marca_materia):
                extra = f' href="#" data-materia="{marca_materia}"'
            elif rota:
                extra = f' href="#" data-materia="{html_mod.escape(rota.group(1))}"'
            elif href.lower().startswith('mailto:') and '@' in href:
                extra = f' href="{html_mod.escape(href.strip())}"'
            else:
                endereco = endereco_absoluto(href, self.base)
                sha = self.anexo(endereco) if (endereco and self.anexo) else None
                if sha and _SHA.fullmatch(sha):
                    extra = f' href="#" data-anexo="{sha}"'
                elif endereco:
                    extra = (f' href="{html_mod.escape(_sem_token(endereco))}" target="_blank" '
                             'rel="noopener noreferrer"')
        elif tag == 'img':
            endereco = endereco_absoluto(attrs.get('src') or '', self.base)
            sha = attrs.get('data-midia') if _SHA.fullmatch(attrs.get('data-midia') or '') else None
            if not sha and endereco and self.imagem:
                sha = self.imagem(endereco)
            if not sha or not _SHA.fullmatch(sha):
                return
            alt = (attrs.get('alt') or '').strip()[:200]
            extra = f' data-midia="{sha}"' + (f' alt="{html_mod.escape(alt)}"' if alt else ' alt=""')
        elif tag in ('td', 'th'):
            for nome in ('colspan', 'rowspan'):
                valor = (attrs.get(nome) or '').strip()
                if valor.isdigit() and 1 < int(valor) <= 50:
                    extra += f' {nome}="{int(valor)}"'
        elif tag == 'ol':
            valor = (attrs.get('start') or '').strip()
            if valor.isdigit() and int(valor) > 1:
                extra = f' start="{int(valor)}"'
        self._abrir(tag, extra)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        tag = RENOMEAR.get(tag, tag)
        if tag not in VAZIAS and self.abertas and self.abertas[-1][0] == tag:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self._fora:
            if tag == self._fora[-1]:
                self._fora.pop()
            return
        tag = RENOMEAR.get(tag, tag)
        if all(aberta != tag for aberta, _b in self.abertas):
            return
        while self.abertas:
            aberta, bloco = self.abertas.pop()
            self._fechar(aberta, bloco)
            if aberta == tag:
                break

    def handle_data(self, data):
        if self._fora:
            return
        saida = self.filtro(data) if self.filtro else data
        self._escrever(html_mod.escape(saida, quote=False), data)   # o bloco é julgado pelo texto original

    def resultado(self):
        while self.abertas:
            self._fechar(*self.abertas.pop())
        return ''.join(self.pilha[0]['partes'])


_VAZIO = re.compile(r'<(p|div|span|strong|b|em|i|u|li|h2|h3|h4|blockquote|figure)>(?:\s|\xa0|<br>)*</\1>')


def limpar_html(conteudo, base='', imagem=None, anexo=None, filtro=None, bloquear=None):
    """A matéria só com texto e estrutura. ``imagem(url)``/``anexo(url)`` devolvem o sha da cópia guardada (ou None);
    ``filtro(texto)`` troca cada trecho de texto; ``bloquear(texto)`` True tira o bloco inteiro (parágrafo, item, linha)."""
    leitor = _Limpeza(base, imagem, anexo, filtro, bloquear)
    try:
        leitor.feed(conteudo or '')
        leitor.close()
    except Exception as exc:  # noqa: BLE001 — HTML quebrado: o que deu para ler vale
        logger.info('Espelho: HTML que não abriu inteiro: %s', exc)
    saida = leitor.resultado()
    for _ in range(3):
        saida = _VAZIO.sub('', saida)
    saida = re.sub(r'(?:<br>\s*){3,}', '<br><br>', saida).strip()
    return '' if len(saida) > MAX_HTML else saida


# ---------------------------------------------------------------------------
# Arquivos
# ---------------------------------------------------------------------------
def extensao(nome):
    return (nome or '').rsplit('/', 1)[-1].rsplit('.', 1)[-1].lower() if '.' in (nome or '') else ''


def tipo_do_arquivo(nome):
    ext = extensao(nome)
    return next((tipo for tipo, exts in TIPOS if ext in exts), 'outro')


def nome_do_endereco(endereco, padrao='arquivo'):
    caminho = urlsplit(endereco or '').path
    nome = unquote(caminho.rstrip('/').rsplit('/', 1)[-1]).strip()
    return (re.sub(r'[\x00-\x1f"\\/]+', '_', nome) or padrao)[:120]


def guardar_arquivo(dados, nome):
    """{'sha', 'caminho', 'nome', 'tipo', 'tamanho'} do arquivo guardado (ou None)."""
    if not dados or not _parece(tipo_do_arquivo(nome), extensao(nome), dados):
        return None
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage
    sha = hashlib.sha256(dados).hexdigest()[:40]
    ext = extensao(nome)
    caminho = f'{PASTA_ARQUIVOS}{sha}' + (f'.{ext}' if re.fullmatch(r'[a-z0-9]{1,5}', ext) else '')
    try:
        if not default_storage.exists(caminho):
            default_storage.save(caminho, ContentFile(dados))
    except Exception as exc:  # noqa: BLE001 — armazenamento fora: segue sem a cópia
        logger.warning('Espelho: não consegui guardar %s: %s', nome, exc)
        return None
    return {'sha': sha, 'caminho': caminho, 'nome': (nome or 'arquivo')[:120], 'tipo': tipo_do_arquivo(nome),
            'tamanho': len(dados)}


def _parece(tipo, ext, dados):
    """O arquivo é mesmo do tipo do nome? (página de erro em HTML com nome de PDF não é guardada)"""
    inicio = dados[:16]
    if tipo == 'pdf':
        return b'%PDF-' in dados[:1024]
    if tipo == 'zip' or ext in ('docx', 'pptx', 'xlsx', 'xlsm'):
        return inicio.startswith(b'PK')
    if tipo == 'imagem':
        return inicio.startswith((b'\x89PNG', b'\xff\xd8', b'GIF8', b'RIFF'))
    return not inicio.lstrip().lower().startswith((b'<!doctype html', b'<html'))


def mime_de(nome):
    return MIME.get(extensao(nome), 'application/octet-stream')


def icone_de(tipo):
    return ICONES.get(tipo, 'fa-file')


def tamanho_legivel(n):
    n = int(n or 0)
    if n >= 1024 * 1024:
        return f'{n / 1024 / 1024:.1f} MB'.replace('.', ',')
    return f'{max(1, round(n / 1024))} KB'


def _zip(dados):
    try:
        return zipfile.ZipFile(io.BytesIO(dados or b''))
    except (zipfile.BadZipFile, ValueError, OSError):
        return None


def nomes_do_zip(dados):
    z = _zip(dados)
    if z is None:
        return []
    with z:
        return [i.filename for i in z.infolist() if not i.is_dir()][:MAX_NOMES_ZIP]


def imagens_do_zip(dados):
    """Os bytes das imagens de dentro do ZIP (as primeiras, até o limite)."""
    z = _zip(dados)
    if z is None:
        return []
    saida = []
    with z:
        for i in z.infolist():
            if len(saida) >= MAX_IMAGENS_ZIP:
                break
            if i.is_dir() or tipo_do_arquivo(i.filename) != 'imagem' or i.file_size > MAX_IMAGEM_ZIP:
                continue
            try:
                saida.append(z.read(i))
            except Exception:  # noqa: BLE001 — arquivo quebrado dentro do ZIP
                continue
    return saida


def texto_do_arquivo(nome, dados):
    """O texto de um PDF, Word, PowerPoint ou Excel ('' para o resto)."""
    from .conteudos_vivo import texto_do_pdf
    tipo = tipo_do_arquivo(nome)
    if tipo == 'pdf':
        return texto_do_pdf(dados)
    if extensao(nome) in ('docx', 'pptx', 'xlsx', 'xlsm', 'csv', 'txt'):
        from .anexos import AnexoRecusado, texto_do_documento
        try:
            return texto_do_documento(nome, dados)
        except AnexoRecusado:
            return ''
    return ''


# ---------------------------------------------------------------------------
# Na tela
# ---------------------------------------------------------------------------
def para_tela(html, url_midia, url_anexo, url_materia, midias, anexos):
    """Troca as marcas pelos endereços do portal; imagem ou anexo que não é deste conteúdo sai."""
    def imagem(m):
        sha = m.group(1)
        if sha not in midias:
            return ''
        return m.group(0).replace(f'data-midia="{sha}"', f'src="{url_midia(sha)}" loading="lazy" decoding="async"')

    def anexo(m):
        sha = m.group(1)
        if sha not in anexos:
            return 'href="#"'
        destino = url_anexo(sha)
        if destino.startswith('#'):                     # o PDF que abre no leitor da própria página
            return f'href="{destino}" data-abre-pdf'
        return f'href="{destino}" target="_blank" rel="noopener"'

    def materia(m):
        destino = url_materia(m.group(1))
        return f'href="{destino}"' if destino else 'href="#"'

    saida = re.sub(r'<img data-midia="([0-9a-f]{40})"[^>]*>', imagem, html or '')
    saida = re.sub(r'href="#" data-anexo="([0-9a-f]{40})"', anexo, saida)
    return re.sub(r'href="#" data-materia="([\w/-]+)"', materia, saida)
