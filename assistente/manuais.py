"""As POPs e as páginas de manuais do Conteúdos Vivo lidas por inteiro: cada anexo vira um documento do acervo.

Pedido de 23/12/2026: "ler todos os manuais inclusos dentro desse link, pop a pop, pdf a pdf". O robô lia o texto só dos
5 primeiros anexos de uma matéria e largava os acima de 25 MB; nessa página são 36, e os arquitetônicos passam de 100 MB.

* entram as matérias de ``MATERIAS`` e a seção das POPs (liberadas no mesmo dia, "Pode fazer"; têm até 54 anexos). O
  índice da busca fica na memória de cada processo do portal: antes de abrir outra seção, medir;
* além do PDF: PowerPoint, Word, Excel e zip com um PDF dentro. Planilha antiga (.xls) não abre e fica avisada;
* o documento leva o nome do link ("Manual de acessibilidade") e cada trecho diz a página. O caminho termina no número do
  arquivo no portal: arquivo trocado ganha número novo, então o já lido não é baixado de novo;
* o texto dos manuais sai do documento da matéria (``texto_do_pai``), para não ocupar a busca duas vezes; o
  ``ItemConteudo`` não muda, e completar manual não vira novidade "Atualizado";
* link sem nada escrito não entra: nas POPs é resto de edição e aponta para arquivo fora da página (23/12/2026: a versão 28
  da POP de Smartphones era lida junto da 29). CPF que aparece em tela de exemplo não é guardado;
* restrição e saída do ar acompanham a matéria (``acompanhar``);
* dois links para o mesmo arquivo (Platinum e V, 2018 e 2019) guardam o texto uma vez só, com os dois nomes no título;
* página só de imagem não tem texto para ler: fica contada na observação. ``imagens`` recebe o texto lido à parte.
"""
import hashlib
import logging
import os
import re
import shutil
import tempfile
import zipfile
from html.parser import HTMLParser

from django.core.files.storage import default_storage
from django.db import transaction

from .conhecimento_acervo import PEDACO_TXT, _pedacos
from .models import FonteConhecimento, TrechoConhecimento

logger = logging.getLogger(__name__)

MATERIAS = {'manuais-operacionais-tudo-o-que-voce-precisa-em-um-so-lugar'}
SECOES = {'POP'}
MAX_MANUAL = 200 * 1024 * 1024
POUCO_TEXTO = 400          # página com menos letras que isso aceita o texto lido da imagem, se ele disser mais
PESO_OBRA = 0.6            # manual arquitetônico: é um terço da busca e "instalar", "piso" e "ponto" casam com tudo
PESO_ANTIGO = 0.5          # manual de ano anterior: na busca, vem depois do atual que diz o mesmo
MAX_NO_ZIP = 30
MAX_OFFICE = 60 * 1024 * 1024
SEM_TEXTO = 15              # menos que isso é número de página ou nada: a página é só imagem


def e_de_manuais(item):
    return (item.secao in SECOES or item.chave.rsplit('/', 1)[-1] in MATERIAS) and not item.so_metadados


def _todos(item):
    return FonteConhecimento.objects.filter(caminho__contains=f'/{item.chave}/arquivo/')


def do_item(item):
    """Os manuais da matéria que estão na busca."""
    return _todos(item).filter(ativa=True)


def anexos_por_materia(itens):
    """[{'item', 'lidos': [documento], 'faltam': [(endereço, nome)]}]: o que há dentro de cada POP e página de manuais."""
    documentos = list(FonteConhecimento.objects.filter(ativa=True, caminho__contains='/arquivo/')
                      .only('id', 'titulo', 'caminho').order_by('titulo'))
    saida = []
    for item in itens:
        lidos = [f for f in documentos if f'/{item.chave}/arquivo/' in f.caminho]
        numeros = {f.caminho.rsplit('/', 1)[-1] for f in lidos}
        saida.append({'item': item, 'lidos': lidos, 'faltam': [
            (url, nome) for url, nome in links_dos_manuais(item) if _numero(url) not in numeros]})
    return saida


_ANTIGO = 'anos anteriores'
_DE_OBRA = re.compile(r'arquitet|fachada|letreiro|rodap|bancada|mobili|vitrine|piso|parede|forro|ilumina|reforma|obra\b|'
                      r'layout|silver|platinum|p[uú]rpura|novo conceito', re.IGNORECASE)


def peso_do_manual(fonte):
    if '/arquivo/' not in fonte.caminho:
        return 1.0
    titulo = fonte.titulo.lower()
    return PESO_ANTIGO if _ANTIGO in titulo else PESO_OBRA if 'arquitet' in titulo else 1.0


def o_do_ano_primeiro(pergunta, achados):
    """[(pontos, trecho)]: quem pede o manual de um ano ("arquitetônico de 2018") recebe primeiro o daquele ano;
    e o manual arquitetônico volta ao peso cheio quando a pergunta é da obra da loja."""
    anos, obra = re.findall(r'\b20[12]\d\b', pergunta or ''), _DE_OBRA.search(pergunta or '')
    if not anos and not obra:
        return achados

    def pontos(achado):
        titulo = achado[1].fonte.titulo.lower()
        if _ANTIGO in titulo:
            return achado[0] * (4 if any(ano in titulo for ano in anos) else 1)
        return achado[0] / PESO_OBRA if obra and peso_do_manual(achado[1].fonte) == PESO_OBRA else achado[0]
    return sorted(achados, key=pontos, reverse=True)


def _caminho(item, numero):
    from .robo_conteudos import caminho_no_acervo
    return f'{caminho_no_acervo(item)}/arquivo/{numero}'[:255]


# ---------------------------------------------------------------------------
# O nome de cada manual
# ---------------------------------------------------------------------------
class _Links(HTMLParser):
    """[(endereço ou sha, nome)] — o nome curto ("3G", "2013") leva junto o que o parágrafo dizia antes dele."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self._bloco, self._alvo, self._nome = [], '', None, ''
        self._ultimo = None                    # (alvo, nome) do link que acabou de fechar, sem nada escrito depois

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('p', 'li', 'div', 'tr', 'h1', 'h2', 'h3', 'h4'):
            self._bloco, self._ultimo = '', None
        if tag == 'a':
            self._alvo, self._nome = attrs.get('data-anexo') or attrs.get('href') or '', ''
        if tag == 'img' and self._alvo is not None:
            self._nome += attrs.get('alt') or ' imagem '

    def handle_data(self, data):
        if self._alvo is None:
            self._bloco += data
            self._ultimo = None if data.strip() else self._ultimo
        else:
            self._nome += data

    def handle_endtag(self, tag):
        if tag != 'a' or self._alvo is None:
            return
        inteiro = self._nome
        if self._ultimo and self._ultimo[0] == self._alvo:      # um nome partido em dois links: "R" + "egularização"
            inteiro = self._ultimo[1] + self._nome
            self.links.pop()
        nome = re.sub(r'\s+', ' ', inteiro).strip(' :;,.')
        if nome:
            self._ultimo = (self._alvo, inteiro)
            antes = re.sub(r'\s+', ' ', self._bloco).strip(' :;,.')
            if len(nome) < 6 and antes:
                antes = re.sub(r'^baixe (também |tambem )?(os |as |o |a )?', '', re.sub(r'( e|,)+$', '', antes), flags=re.I)
                nome = f'{antes[:1].upper()}{antes[1:]}'[-120:] + f' {nome}'
            self.links.append((self._alvo, nome[:200]))
        self._alvo = None


def links_dos_manuais(item):
    """[(endereço, nome)] dos arquivos da matéria, na ordem da página."""
    from .conteudos_vivo import e_anexo, sem_token
    extra = item.extra or {}
    por_sha = {}                               # dois links para o mesmo arquivo têm a mesma cópia: um endereço para cada
    for a in extra.get('arquivos') or []:
        if isinstance(a, dict):
            por_sha.setdefault(a.get('sha'), []).append(a.get('origem'))
    leitor = _Links()
    leitor.feed(item.html or '')
    saida = {}
    for alvo, nome in leitor.links:
        origens = por_sha.get(alvo) or [sem_token(alvo)]
        url = next((u for u in origens if u not in saida), origens[0])
        if e_anexo(url):
            saida.setdefault(url, nome)
    return list(saida.items())


def _numero(url):
    return re.sub(r'[^\w.-]', '_', url.split('?')[0].rstrip('/').rsplit('/', 1)[-1])[:60]


# ---------------------------------------------------------------------------
# A leitura
# ---------------------------------------------------------------------------
def paginas_do_pdf(caminho, imagens=None):
    """[texto] de cada página, ou None se o arquivo não for um PDF que abra."""
    import pypdfium2
    with open(caminho, 'rb') as f:
        if b'%PDF-' not in f.read(1024):
            return None
    try:
        pdf = pypdfium2.PdfDocument(caminho)
    except Exception:  # noqa: BLE001 — arquivo quebrado ou com senha
        return None
    imagens, saida = imagens or {}, []
    try:
        for n in range(len(pdf)):
            try:
                pagina = pdf[n]
                area = pagina.get_textpage()
                texto = area.get_text_bounded()
                area.close()
                pagina.close()
            except Exception:  # noqa: BLE001 — uma página ruim não perde o manual
                texto = ''
            texto = re.sub(r'\n\s*\n+', '\n', texto.replace('\r\n', '\n').replace('\x00', '')).strip()
            lida = (imagens.get(n + 1) or '').replace('\x00', '').strip()
            saida.append(lida if len(texto) < POUCO_TEXTO and len(lida) > len(texto) else texto)
    finally:
        pdf.close()
    return saida


def _sem_cpf(texto):
    def seguido(m):                            # 11 números juntos também são telefone e pedido: só o que fecha a conta do CPF
        n = [int(x) for x in m.group(0)]
        certo = len(set(n)) > 1 and all(
            sum(a * b for a, b in zip(n[:k], range(k + 1, 1, -1))) * 10 % 11 % 10 == n[k] for k in (9, 10))
        return '[CPF]' if certo else m.group(0)
    return re.sub(r'(?<!\d)\d{11}(?!\d)', seguido, re.sub(r'(?<!\d)\d{3}\.\d{3}\.\d{3} ?- ?\d\d(?!\d)', '[CPF]', texto))


def _imagem_ou_vazio(inicio):
    return not inicio or inicio.startswith((b'\x89PNG', b'\xff\xd8\xff', b'GIF8', b'RIFF'))


def partes_do_arquivo(caminho, imagens=None):
    """([texto], 'página' | 'slide' | 'parte'); ([], '') para ícone solto; None se não der para ler."""
    with open(caminho, 'rb') as f:
        inicio = f.read(8)
    if _imagem_ou_vazio(inicio):
        return [], ''
    paginas = None if inicio.startswith(b'PK') else paginas_do_pdf(caminho, imagens)     # zip pode ter um PDF à vista
    if paginas is not None:
        return paginas, 'página'
    if not zipfile.is_zipfile(caminho):
        return None
    with zipfile.ZipFile(caminho) as z:
        nomes = z.namelist()
        pdfs = [n for n in nomes if n.lower().endswith('.pdf') and not n.startswith('__MACOSX')][:MAX_NO_ZIP]
        if len(pdfs) == 1 and z.getinfo(pdfs[0]).file_size <= MAX_MANUAL:
            dentro = f'{caminho}.pdf'
            with z.open(pdfs[0]) as origem, open(dentro, 'wb') as saida:
                shutil.copyfileobj(origem, saida)
            paginas = paginas_do_pdf(dentro, imagens)
            return None if paginas is None else (paginas, 'página')
        if pdfs:                                   # vários formulários num zip: um por parte
            partes = []
            for n in pdfs:
                if z.getinfo(n).file_size > MAX_OFFICE:
                    continue
                with z.open(n) as origem, open(f'{caminho}.pdf', 'wb') as saida:
                    shutil.copyfileobj(origem, saida)
                texto = '\n'.join(paginas_do_pdf(f'{caminho}.pdf') or [])
                partes.append(f'{os.path.splitext(os.path.basename(n))[0]}\n{texto}')
            return partes, 'parte'
    ext = next((e for pasta, e in (('ppt/', 'pptx'), ('word/', 'docx'), ('xl/', 'xlsx'))
                if any(n.startswith(pasta) for n in nomes)), '')
    if not ext or os.path.getsize(caminho) > MAX_OFFICE:
        return None
    from .anexos import AnexoRecusado, texto_do_documento
    try:
        with open(caminho, 'rb') as f:
            texto = texto_do_documento(f'arquivo.{ext}', f.read()).replace('\x00', '')
    except AnexoRecusado:
        return None
    if ext != 'pptx':
        return _pedacos(texto), 'parte'
    pedacos = re.split(r'(?m)^--- Slide (\d+) ---\n', texto)
    slides = {int(n): t.strip() for n, t in zip(pedacos[1::2], pedacos[2::2])}
    return [slides.get(n, '') for n in range(1, max(slides, default=0) + 1)], 'slide'


def trechos_das_paginas(nome, paginas, unidade='página', de=''):
    """[(referência, título, texto)]: páginas curtas seguidas vão juntas; a comprida é cortada. ``de``: a POP do anexo."""
    de = f' · {de}' if de and de.lower() not in nome.lower() else ''
    saida, junto, inicio, fim = [], '', 0, 0

    def fecha():
        if junto:
            ref = f'{unidade} {inicio}' if inicio == fim else f'{unidade}s {inicio} a {fim}'
            saida.append((ref, f'{nome} · {ref}{de}'[:255], junto))
    for n, texto in enumerate(paginas, 1):
        if not texto:
            continue
        if junto and len(junto) + len(texto) > PEDACO_TXT:
            fecha()
            junto = ''
        if len(texto) > PEDACO_TXT:
            saida += [(f'{unidade} {n}', f'{nome} · {unidade} {n}{de}'[:255], p) for p in _pedacos(texto)]
            continue
        junto, inicio, fim = (f'{junto}\n{texto}', inicio, n) if junto else (texto, n, n)
    fecha()
    return saida


def ler(item, baixar, imagens=None, de_novo=False, avisar=None):
    """Lê os manuais que faltam e tira da busca os que saíram da página. {'lidos', 'faltaram': [nomes]}.

    ``baixar(url, destino)`` grava o arquivo em ``destino`` e devolve True; a cópia que o robô já guardou vem antes.
    ``imagens``: {número do arquivo: {página: texto lido da imagem}}.
    """
    guardados = {a.get('origem'): a.get('caminho') for a in (item.extra or {}).get('arquivos') or [] if isinstance(a, dict)}
    ja = {f.caminho.rsplit('/', 1)[-1]: f for f in _todos(item)}
    links, lidos, faltaram = links_dos_manuais(item), 0, []
    por_texto = {f.assinatura: f.pk for f in ja.values()}
    for n, (url, nome) in enumerate(links, 1):
        numero = _numero(url)
        if numero in ja and not de_novo:
            if not ja[numero].ativa:                  # voltou para a página (ou a matéria voltou ao ar)
                FonteConhecimento.objects.filter(pk=ja[numero].pk).update(ativa=True)
            continue
        if avisar:
            avisar(f'Manual {n} de {len(links)}: {nome}')
        with tempfile.TemporaryDirectory(prefix='rc-manual-') as pasta:
            destino = os.path.join(pasta, 'manual.pdf')
            try:
                veio = _da_copia(guardados.get(url), destino) or baixar(url, destino)
                lido = partes_do_arquivo(destino, (imagens or {}).get(numero)) if veio else None
            except Exception as exc:  # noqa: BLE001 — um manual não derruba os outros
                logger.warning('Manuais: %s não foi lido: %s', nome, exc)
                lido = None
        if lido is None:
            faltaram.append(nome)
            continue
        if not lido[0]:                               # ícone solto na página: não é documento
            continue
        _gravar(item, numero, nome, *lido, por_texto)
        lidos += 1
    fora = [f.pk for k, f in ja.items() if f.ativa and k not in {_numero(u) for u, _n in links}]
    if fora:
        FonteConhecimento.objects.filter(pk__in=fora).update(ativa=False)
    return {'lidos': lidos, 'faltaram': faltaram, 'sairam': len(fora)}


def _da_copia(caminho, destino):
    if not caminho:
        return False
    try:
        with default_storage.open(caminho, 'rb') as origem, open(destino, 'wb') as saida:
            for pedaco in iter(lambda: origem.read(1024 * 1024), b''):
                saida.write(pedaco)
        return True
    except Exception:  # noqa: BLE001 — cópia sumiu: baixa do portal
        return False


def _gravar(item, numero, nome, paginas, unidade, por_texto):
    from .robo_conteudos import _sem_segredo
    paginas = [_sem_cpf(_sem_segredo(p)) for p in paginas]
    sem = sum(len(p) < SEM_TEXTO for p in paginas)
    trechos = trechos_das_paginas(nome, paginas, unidade, item.titulo if item.secao in SECOES else '') or [('manual inteiro', nome, f'{nome} (só imagens, sem texto para ler)')]
    aviso = f' · {sem} {unidade}{"s" if sem > 1 else ""} só de imagem, sem texto' if sem else ''
    assinatura, caminho = hashlib.sha256('\f'.join(paginas).encode()).hexdigest()[:40], _caminho(item, numero)
    gemeo = FonteConhecimento.objects.filter(pk=por_texto.get(assinatura), ativa=True).exclude(caminho=caminho).first()
    if gemeo and any(paginas):                 # o mesmo arquivo em outro link: o texto fica num só, com os dois nomes
        if nome not in gemeo.titulo:
            gemeo.titulo = f'{gemeo.titulo} e {nome}'[:200]
            gemeo.save(update_fields=['titulo', 'atualizada_em'])
        trechos = [('manual inteiro', nome, f'{nome}: é o mesmo arquivo de "{gemeo.titulo}".')]
        assinatura = f'igual-{gemeo.pk}'
    campos = {'titulo': nome[:200], 'tipo': FonteConhecimento.VIVO, 'ativa': True,
              'edicao': f'{item.titulo[:50]} · {len(paginas)} {unidade}{"s" if len(paginas) > 1 else ""}'[:80],
              'assinatura': assinatura,
              'observacao': f'Lido pelo robô · {item.link}{aviso}'}
    with transaction.atomic():
        fonte, _nova = FonteConhecimento.objects.update_or_create(caminho=caminho, defaults=campos)
        por_texto[assinatura] = fonte.pk
        fonte.trechos.all().delete()
        TrechoConhecimento.objects.bulk_create(
            [TrechoConhecimento(fonte=fonte, ordem=i, referencia=ref[:120], titulo=tit, texto=txt)
             for i, (ref, tit, txt) in enumerate(trechos, 1)], batch_size=500)


# ---------------------------------------------------------------------------
# Junto com a matéria
# ---------------------------------------------------------------------------
def acompanhar(item, ativa):
    """Os manuais seguem a matéria: caminho restrito quando ela é, fora da busca quando ela sai do ar."""
    if not e_de_manuais(item):
        return
    for f in do_item(item):
        caminho = _caminho(item, f.caminho.rsplit('/', 1)[-1])
        if f.caminho != caminho or not ativa:
            f.caminho, f.ativa = caminho, ativa
            f.save(update_fields=['caminho', 'ativa', 'atualizada_em'])


def texto_do_pai(item):
    """(texto, marca) do documento da matéria: sem os anexos que têm documento próprio e sem os de link vazio."""
    texto = item.conteudo or ''
    if not e_de_manuais(item):
        return texto, ''
    proprios = {f.caminho.rsplit('/', 1)[-1] for f in do_item(item)}
    na_pagina = {_numero(u) for u, _n in links_dos_manuais(item)}
    partes = re.split(r'(?m)^### Anexo ([^\n]+)\n', texto)
    saida, tirados = partes[0], []
    for nome, corpo in zip(partes[1::2], partes[2::2]):
        if nome.strip() in proprios or nome.strip() not in na_pagina:
            tirados.append(nome.strip())
        else:
            saida += f'### Anexo {nome}\n{corpo}'
    return saida.strip(), hashlib.sha256('|'.join(tirados).encode()).hexdigest()[:8] if tirados else ''
