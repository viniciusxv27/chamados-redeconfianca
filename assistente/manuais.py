"""As páginas de manuais do Conteúdos Vivo lidas por inteiro: cada PDF vira um documento do acervo.

Pedido de 23/12/2026: "ler todos os manuais inclusos dentro desse link, pop a pop, pdf a pdf". O robô lia o texto só dos
5 primeiros anexos de uma matéria e largava os acima de 25 MB; nessa página são 36, e os arquitetônicos passam de 100 MB.

* só as matérias de ``MATERIAS`` entram: o índice da busca fica na memória de cada processo do portal, então abrir isso
  para todas (as POPs têm até 54 anexos) é decisão à parte;
* o documento leva o nome do link ("Manual de acessibilidade") e cada trecho diz a página. O caminho termina no número do
  arquivo no portal: arquivo trocado ganha número novo, então o já lido não é baixado de novo;
* o texto dos manuais sai do documento da matéria (``texto_do_pai``), para não ocupar a busca duas vezes; o
  ``ItemConteudo`` não muda, e completar manual não vira novidade "Atualizado";
* restrição e saída do ar acompanham a matéria (``acompanhar``);
* dois links para o mesmo arquivo (Platinum e V, 2018 e 2019) guardam o texto uma vez só, com os dois nomes no título;
* página só de imagem não tem texto para ler: fica contada na observação. ``imagens`` recebe o texto lido à parte.
"""
import hashlib
import logging
import os
import re
import tempfile
from html.parser import HTMLParser

from django.core.files.storage import default_storage
from django.db import transaction

from .conhecimento_acervo import PEDACO_TXT, _pedacos
from .models import FonteConhecimento, TrechoConhecimento

logger = logging.getLogger(__name__)

MATERIAS = {'manuais-operacionais-tudo-o-que-voce-precisa-em-um-so-lugar'}
MAX_MANUAL = 200 * 1024 * 1024
POUCO_TEXTO = 400          # página com menos letras que isso aceita o texto lido da imagem, se ele disser mais
PESO_ANTIGO = 0.5          # manual de ano anterior: na busca, vem depois do atual que diz o mesmo
SEM_TEXTO = 15              # menos que isso é número de página ou nada: a página é só imagem


def e_de_manuais(item):
    return item.chave.rsplit('/', 1)[-1] in MATERIAS and not item.so_metadados


def _todos(item):
    return FonteConhecimento.objects.filter(caminho__contains=f'/{item.chave}/arquivo/')


def do_item(item):
    """Os manuais da matéria que estão na busca."""
    return _todos(item).filter(ativa=True)


def peso_do_manual(fonte):
    antigo = '/arquivo/' in fonte.caminho and re.search(r'\banos anteriores\b', fonte.titulo, re.IGNORECASE)
    return PESO_ANTIGO if antigo else 1.0


def o_do_ano_primeiro(pergunta, achados):
    """[(pontos, trecho)]: quem pede o manual de um ano ("arquitetônico de 2018") recebe primeiro o daquele ano."""
    anos = re.findall(r'\b20[12]\d\b', pergunta or '')
    if not anos:
        return achados
    return sorted(achados, key=lambda a: -a[0] * (4 if peso_do_manual(a[1].fonte) < 1
                                                  and any(ano in a[1].fonte.titulo for ano in anos) else 1))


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

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('p', 'li', 'div', 'tr', 'h1', 'h2', 'h3', 'h4'):
            self._bloco = ''
        if tag == 'a':
            self._alvo, self._nome = attrs.get('data-anexo') or attrs.get('href') or '', ''

    def handle_data(self, data):
        if self._alvo is None:
            self._bloco += data
        else:
            self._nome += data

    def handle_endtag(self, tag):
        if tag != 'a' or self._alvo is None:
            return
        nome = re.sub(r'\s+', ' ', self._nome).strip(' :;,.')
        if nome:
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
    for url in extra.get('anexos') or []:          # arquivo sem texto no link: entra com o número
        saida.setdefault(url, f'{item.titulo[:150]} · arquivo {_numero(url)}')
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


def trechos_das_paginas(nome, paginas):
    """[(referência, título, texto)]: páginas curtas seguidas vão juntas; a comprida é cortada."""
    saida, junto, inicio, fim = [], '', 0, 0

    def fecha():
        if junto:
            ref = f'página {inicio}' if inicio == fim else f'páginas {inicio} a {fim}'
            saida.append((ref, f'{nome} · {ref}'[:255], junto))
    for n, texto in enumerate(paginas, 1):
        if not texto:
            continue
        if junto and len(junto) + len(texto) > PEDACO_TXT:
            fecha()
            junto = ''
        if len(texto) > PEDACO_TXT:
            saida += [(f'página {n}', f'{nome} · página {n}'[:255], p) for p in _pedacos(texto)]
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
                paginas = paginas_do_pdf(destino, (imagens or {}).get(numero)) if veio else None
            except Exception as exc:  # noqa: BLE001 — um manual não derruba os outros
                logger.warning('Manuais: %s não foi lido: %s', nome, exc)
                paginas = None
        if paginas is None:
            faltaram.append(nome)
            continue
        _gravar(item, numero, nome, paginas, por_texto)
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


def _gravar(item, numero, nome, paginas, por_texto):
    sem = sum(len(p) < SEM_TEXTO for p in paginas)
    trechos = trechos_das_paginas(nome, paginas) or [('manual inteiro', nome, f'{nome} (só imagens, sem texto para ler)')]
    aviso = f' · {sem} página{"s" if sem > 1 else ""} só de imagem, sem texto' if sem else ''
    assinatura, caminho = hashlib.sha256('\f'.join(paginas).encode()).hexdigest()[:40], _caminho(item, numero)
    gemeo = FonteConhecimento.objects.filter(pk=por_texto.get(assinatura), ativa=True).exclude(caminho=caminho).first()
    if gemeo and any(paginas):                 # o mesmo arquivo em outro link: o texto fica num só, com os dois nomes
        if nome not in gemeo.titulo:
            gemeo.titulo = f'{gemeo.titulo} e {nome}'[:200]
            gemeo.save(update_fields=['titulo', 'atualizada_em'])
        trechos = [('manual inteiro', nome, f'{nome}: é o mesmo arquivo de "{gemeo.titulo}".')]
        assinatura = f'igual-{gemeo.pk}'
    campos = {'titulo': nome[:200], 'tipo': FonteConhecimento.VIVO, 'ativa': True,
              'edicao': f'{item.titulo[:50]} · {len(paginas)} páginas'[:80],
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
    """(texto, marca) do documento da matéria: sem os anexos que têm documento próprio."""
    texto = item.conteudo or ''
    if not e_de_manuais(item):
        return texto, ''
    proprios = {f.caminho.rsplit('/', 1)[-1] for f in do_item(item)}
    partes = re.split(r'(?m)^### Anexo ([^\n]+)\n', texto)
    saida, tirados = partes[0], []
    for nome, corpo in zip(partes[1::2], partes[2::2]):
        if nome.strip() in proprios:
            tirados.append(nome.strip())
        else:
            saida += f'### Anexo {nome}\n{corpo}'
    return saida.strip(), hashlib.sha256('|'.join(tirados).encode()).hexdigest()[:8] if tirados else ''
