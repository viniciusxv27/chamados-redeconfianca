"""Foto do setor (28/12/2026): enviada em /users/manage/sectors/ e usada no pódio do BSC por loja.

Não é o escudo do time (``Sector.team_logo``), que continua guardado. A foto sai do celular com vários MB e com a
localização de onde foi tirada: aqui ela vira um JPEG de até 1000 px, em pé e sem esses dados.
"""
import io
import logging

from django.core.files.base import ContentFile
from django.db import transaction

logger = logging.getLogger(__name__)
LADO_MAXIMO = 1000
TAMANHO_MAXIMO = 20 * 1024 * 1024
FORMATOS = ('JPEG', 'PNG', 'WEBP')
ACEITA = 'image/jpeg,image/png,image/webp'
ERRO_FORMATO = 'A foto precisa ser uma imagem JPG, PNG ou WEBP.'


class FotoInvalida(ValueError):
    """O texto vai direto para a pessoa."""


def preparar(arquivo) -> bytes:
    """O JPEG pronto para guardar. ``FotoInvalida`` com o texto para a pessoa quando o arquivo não serve."""
    from PIL import Image, ImageOps
    if arquivo.size > TAMANHO_MAXIMO:
        raise FotoInvalida('A foto passa de 20 MB. Escolha uma menor.')
    try:
        with Image.open(arquivo, formats=FORMATOS) as im:
            if im.width * im.height > 80_000_000:
                raise FotoInvalida('A foto é grande demais. Escolha uma com menos resolução.')
            im.draft('RGB', (LADO_MAXIMO * 2, LADO_MAXIMO * 2))     # JPEG grande já abre reduzido
            im = ImageOps.exif_transpose(im)
            if im.mode in ('RGBA', 'LA', 'P'):
                im = im.convert('RGBA')
                fundo = Image.new('RGB', im.size, 'white')
                fundo.paste(im, mask=im.split()[-1])
                im = fundo
            im = im.convert('RGB')
            im.thumbnail((LADO_MAXIMO, LADO_MAXIMO), Image.Resampling.LANCZOS)
            saida = io.BytesIO()
            im.save(saida, 'JPEG', quality=85, optimize=True)
            return saida.getvalue()
    except FotoInvalida:
        raise
    except Exception as exc:  # noqa: BLE001 — arquivo que não abre como imagem
        raise FotoInvalida(ERRO_FORMATO) from exc


def _apagar_arquivo(campo):
    try:
        campo.storage.delete(campo.name)
    except Exception as exc:  # noqa: BLE001 — sobra um arquivo sem uso; a foto nova já está valendo
        logger.warning('A foto antiga do setor não foi apagada (%s): %s', campo.name, exc)


def guardar(setor, jpeg: bytes, usuario):
    """Grava a foto (ou troca a que havia) e devolve o registro."""
    from .models import FotoSetor
    atual = FotoSetor.objects.filter(setor=setor).first()
    antiga = atual.arquivo if atual else None
    foto = atual or FotoSetor(setor=setor)
    foto.arquivo = ContentFile(jpeg, name='foto.jpg')
    foto.enviada_por = usuario
    foto.save()
    if antiga and antiga.name != foto.arquivo.name:
        _apagar_arquivo(antiga)
    return foto


def remover(setor) -> bool:
    from .models import FotoSetor
    foto = FotoSetor.objects.filter(setor=setor).first()
    if not foto:
        return False
    arquivo = foto.arquivo
    foto.delete()
    _apagar_arquivo(arquivo)
    return True


def urls(setores=None) -> dict:
    """{id do setor: endereço da foto}. Sem foto, o setor não entra."""
    from .models import FotoSetor
    fotos = FotoSetor.objects.only('setor_id', 'arquivo')
    if setores is not None:
        fotos = fotos.filter(setor_id__in=setores)
    # Isolada: se a consulta falhar (tabela ainda não criada), o resto da página continua usando o banco.
    with transaction.atomic():
        return {f.setor_id: f.arquivo.url for f in fotos if f.arquivo}


def urls_ou_nada(setores=None) -> dict:
    """Para as telas: a foto é um enfeite, então falha nela não derruba a página."""
    try:
        return urls(setores)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Fotos dos setores não carregaram: %s', exc)
        return {}
