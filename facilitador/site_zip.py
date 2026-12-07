"""Zip de site no Facilitador (07/12/2026: "Quando o arquivo for zip de site, deve publicar em um link
tambem, para facilitar").

Um .zip com um index.html (na raiz ou dentro de uma pasta única) é um site: na hora de salvar, os
arquivos são extraídos no storage em ``facilitador/sites/<pk>/<versão>/`` e o site abre no mesmo link de
página do HTML (/facilitador/p/<token>/), com as pastas, o CSS, as imagens e as outras páginas. A
versão sai do nome do zip: trocar o zip publica a nova e apaga a antiga, mantendo o link.
"""
import hashlib
import mimetypes
import posixpath
import zipfile

MAX_ARQUIVOS = 3000
MAX_TOTAL_MB = 300
INDICES = ('index.html', 'index.htm')
_IGNORAR = ('__MACOSX/', '.DS_Store', 'Thumbs.db')


class SiteInvalido(Exception):
    pass


def _storage():
    from .models import Recurso
    return Recurso._meta.get_field('arquivo').storage


def pasta(recurso):
    """Onde o site deste zip mora no storage (muda quando o zip é trocado)."""
    versao = hashlib.sha1((recurso.arquivo.name or '').encode()).hexdigest()[:12]
    return f'facilitador/sites/{recurso.pk}/{versao}/'


def _membros(zf):
    """Os arquivos do zip (sem pastas e sem o lixo do macOS/Windows)."""
    saida = []
    for info in zf.infolist():
        nome = info.filename.replace('\\', '/')
        if info.is_dir() or any(p in nome for p in _IGNORAR) or posixpath.basename(nome).startswith('._'):
            continue
        saida.append((info, nome))
    return saida


def raiz_do_site(nomes):
    """A pasta do zip onde está o index.html ('' = raiz), ou None se o zip não é um site."""
    nomes = [n for n in nomes if n]
    if any(n.lower() in INDICES for n in nomes):
        return ''
    topos = {n.split('/', 1)[0] for n in nomes}
    if len(topos) == 1 and all('/' in n for n in nomes):
        topo = topos.pop() + '/'
        if any(n.lower() in {topo.lower() + i for i in INDICES} for n in nomes):
            return topo
    return None


def e_zip_de_site(arquivo):
    """O zip enviado tem index.html? (não lê o conteúdo, só a lista)."""
    try:
        arquivo.seek(0)
        with zipfile.ZipFile(arquivo) as zf:
            return raiz_do_site([n for _, n in _membros(zf)]) is not None
    except (zipfile.BadZipFile, OSError, ValueError):
        return False
    finally:
        try:
            arquivo.seek(0)
        except Exception:  # noqa: BLE001
            pass


def caminho_seguro(caminho):
    """Caminho relativo normalizado, ou None se tenta sair da pasta."""
    caminho = (caminho or '').replace('\\', '/').lstrip('/')
    if not caminho:
        return ''
    limpo = posixpath.normpath(caminho)
    if limpo.startswith('..') or limpo.startswith('/') or '/../' in f'/{limpo}/':
        return None
    return '' if limpo == '.' else limpo


def publicar(recurso, arquivo):
    """Extrai o site do zip no storage. Levanta SiteInvalido (sem index.html, grande demais…)."""
    from django.core.files.base import ContentFile

    storage = _storage()
    destino = pasta(recurso)
    arquivo.seek(0)
    try:
        zf = zipfile.ZipFile(arquivo)
    except (zipfile.BadZipFile, OSError) as exc:
        raise SiteInvalido('O zip está corrompido.') from exc
    with zf:
        membros = _membros(zf)
        raiz = raiz_do_site([n for _, n in membros])
        if raiz is None:
            raise SiteInvalido('O zip não tem um index.html.')
        if len(membros) > MAX_ARQUIVOS:
            raise SiteInvalido(f'O site tem mais de {MAX_ARQUIVOS} arquivos.')
        if sum(i.file_size for i, _ in membros) > MAX_TOTAL_MB * 1024 * 1024:
            raise SiteInvalido(f'O site descompactado passa de {MAX_TOTAL_MB} MB.')
        apagar_pasta(destino)
        for info, nome in membros:
            if raiz and not nome.startswith(raiz):
                continue
            relativo = caminho_seguro(nome[len(raiz):])
            if not relativo:
                continue
            storage.save(destino + relativo, ContentFile(zf.read(info)))
    return destino


def apagar_pasta(prefixo):
    """Apaga tudo debaixo do prefixo no storage (S3 ou disco)."""
    storage = _storage()
    try:
        pastas, arquivos = storage.listdir(prefixo)
    except Exception:  # noqa: BLE001 — pasta que não existe
        return
    for a in arquivos:
        try:
            storage.delete(prefixo.rstrip('/') + '/' + a)
        except Exception:  # noqa: BLE001
            pass
    for p in pastas:
        apagar_pasta(prefixo.rstrip('/') + '/' + p + '/')


def apagar_sites(recurso_pk):
    apagar_pasta(f'facilitador/sites/{recurso_pk}/')


def abrir(recurso, caminho):
    """(bytes, content_type) do arquivo do site, ou None. Pasta → index.html; sem extensão → tenta .html."""
    storage = _storage()
    base = pasta(recurso)
    caminho = caminho_seguro(caminho)
    if caminho is None:
        return None
    candidatos = []
    if not caminho or caminho.endswith('/'):
        candidatos = [caminho + i for i in INDICES]
    else:
        candidatos = [caminho]
        if not posixpath.splitext(caminho)[1]:
            candidatos += [caminho + '/index.html', caminho + '.html']
    for c in candidatos:
        nome = base + c.lstrip('/')
        try:
            with storage.open(nome, 'rb') as f:
                conteudo = f.read()
        except Exception:  # noqa: BLE001 — não existe
            continue
        tipo = mimetypes.guess_type(c)[0] or 'application/octet-stream'
        return conteudo, tipo, c
    return None
