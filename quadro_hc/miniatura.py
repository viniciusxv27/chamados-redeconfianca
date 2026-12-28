"""Miniatura da foto do cadastro para a lista do Quadro de HC (28/12/2026).

As fotos são guardadas como a pessoa mandou: as 169 de hoje somam 171 MB, e a maior tem 7 MB. Na lista elas aparecem em
quadradinhos, então cada uma vira um JPEG de 128 px, feito na primeira vez e guardado no cache. O endereço leva a versão
da foto: trocou a foto, mudou o endereço, e o navegador pode guardar por muito tempo.
"""
import hashlib
import io
import logging

from django.core.cache import cache
from django.urls import reverse

logger = logging.getLogger(__name__)
LADO = 128
DIAS = 30


def _versao(nome):
    return hashlib.md5(f'{nome}:{LADO}'.encode(), usedforsecurity=False).hexdigest()[:10]


def url(u) -> str:
    """Endereço da miniatura, ou '' para quem não tem foto."""
    nome = u.profile_picture.name if u.profile_picture else ''
    return f"{reverse('quadro_hc:foto_pessoa', args=[u.pk])}?v={_versao(nome)}" if nome else ''


def gerar(arquivo) -> bytes:
    from PIL import Image, ImageOps
    with Image.open(arquivo) as im:
        im.draft('RGB', (LADO * 4, LADO * 4))           # JPEG grande já abre reduzido
        im = ImageOps.exif_transpose(im)                # foto de celular deitada fica em pé
        if im.mode in ('RGBA', 'LA', 'P'):
            im = im.convert('RGBA')
            fundo = Image.new('RGB', im.size, 'white')
            fundo.paste(im, mask=im.split()[-1])
            im = fundo
        # O recorte puxa para cima: em retrato, o rosto fica no alto da foto.
        im = ImageOps.fit(im.convert('RGB'), (LADO, LADO), Image.Resampling.LANCZOS, centering=(0.5, 0.25))
        saida = io.BytesIO()
        im.save(saida, 'JPEG', quality=82, optimize=True)
        return saida.getvalue()


def de(u) -> bytes | None:
    """Os bytes da miniatura; None sem foto ou com o arquivo ilegível."""
    if not u.profile_picture:
        return None
    chave = f'quadro_hc:mini:{_versao(u.profile_picture.name)}'
    pronta = cache.get(chave)
    if pronta:
        return pronta
    try:
        with u.profile_picture.open('rb') as f:
            pronta = gerar(f)
    except Exception as e:  # noqa: BLE001 — arquivo que sumiu ou não abre: a lista fica com as iniciais
        logger.warning('Miniatura da pessoa %s não saiu: %s', u.pk, e)
        return None
    cache.set(chave, pronta, DIAS * 86400)
    return pronta
