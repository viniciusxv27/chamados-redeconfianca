"""Organização de Loja (missão 10, Ciclo 1 — dez/2026): as fotos da loja e do estoque.

Quem marca pela loja envia dentro do próprio mês; quem gere a Rotina ADM (Operações) aprova ou reprova. Cada foto
é refeita em JPEG menor antes de subir: ocupa menos e perde os dados do celular (inclusive a localização).
"""
import logging
from io import BytesIO

from django.core.files.base import ContentFile
from django.utils import timezone

logger = logging.getLogger(__name__)

LIMITE_POR_AMBIENTE = 10
TAMANHO_MAXIMO = 20 * 1024 * 1024
LADO_MAXIMO = 2000


def preparar(arquivo):
    """(ContentFile em JPEG, erro)."""
    from PIL import Image, ImageOps
    nome = getattr(arquivo, 'name', '') or 'arquivo'
    if arquivo.size > TAMANHO_MAXIMO:
        return None, f'{nome}: a foto passa de 20 MB.'
    try:
        with Image.open(arquivo) as original:
            if original.format not in ('JPEG', 'PNG', 'WEBP', 'MPO'):
                return None, f'{nome}: envie a foto em JPG, PNG ou WEBP.'
            img = ImageOps.exif_transpose(original).convert('RGB')
        img.thumbnail((LADO_MAXIMO, LADO_MAXIMO))
        saida = BytesIO()
        img.save(saida, 'JPEG', quality=85, optimize=True)
    except Exception:  # noqa: BLE001 — não é imagem, ou está corrompida
        return None, f'{nome}: não é uma foto em JPG, PNG ou WEBP.'
    return ContentFile(saida.getvalue(), name='foto.jpg'), ''


def enviar(loja, competencia, ambiente, arquivos, user):
    """(quantas entraram, [erros])."""
    from .models import EvidenciaGuardiao
    if ambiente not in dict(EvidenciaGuardiao.AMBIENTES):
        return 0, ['Escolha se a foto é da loja ou do estoque.']
    if not arquivos:
        return 0, ['Escolha ao menos uma foto.']
    ja = EvidenciaGuardiao.objects.filter(loja=loja, competencia=competencia, ambiente=ambiente).exclude(
        status=EvidenciaGuardiao.REPROVADA).count()
    if ja + len(arquivos) > LIMITE_POR_AMBIENTE:
        return 0, [f'São até {LIMITE_POR_AMBIENTE} fotos por ambiente no mês (já há {ja}).']
    prontas, erros = [], []
    for a in arquivos:
        foto, erro = preparar(a)
        if erro:
            erros.append(erro)
        else:
            prontas.append(foto)
    n = 0
    for foto in prontas:
        EvidenciaGuardiao.objects.create(loja=loja, competencia=competencia, ambiente=ambiente, foto=foto,
                                         enviada_por=user)
        n += 1
    return n, erros


def excluir(ev):
    """Tira a foto do portal e do armazenamento."""
    arquivo = ev.foto
    nome = arquivo.name if arquivo else ''
    ev.delete()
    if nome:
        try:
            arquivo.storage.delete(nome)
        except Exception:  # noqa: BLE001 — o registro já saiu; o arquivo órfão não trava a tela
            logger.warning('Missão Guardião: foto %s ficou no armazenamento', nome, exc_info=True)


def avaliar(ev, aprovar, motivo, user):
    """Aprova ou reprova uma foto, com a observação para o ADM (29/12/2026; na reprovação ela é obrigatória). O ADM da loja
    recebe o resultado no sino. Devolve o erro, ou ''."""
    motivo = (motivo or '').strip()[:500]
    if not aprovar and not motivo:
        return 'Escreva na observação o motivo da reprovação: é o que a loja precisa corrigir.'
    ev.status = ev.APROVADA if aprovar else ev.REPROVADA
    ev.motivo = motivo
    ev.avaliada_por, ev.avaliada_em = user, timezone.now()
    ev.save(update_fields=['status', 'motivo', 'avaliada_por', 'avaliada_em'])
    ev.avisados = _avisar_adm(ev, user)
    return ''


def adms_da_loja(ev, menos=None):
    """Quem recebe o resultado: os ADMs que atendem a loja da foto e quem a enviou."""
    from . import guardiao, servicos
    pessoas = {p.pk: p for p in guardiao.guardioes() if any(l.pk == ev.loja_id for l in servicos.lojas_da_pessoa(p))}
    if ev.enviada_por_id and ev.enviada_por.is_active:
        pessoas.setdefault(ev.enviada_por_id, ev.enviada_por)
    if menos is not None:
        pessoas.pop(menos.pk, None)
    return list(pessoas.values())


def _avisar_adm(ev, user):
    """Quantos ADMs foram avisados."""
    from core.models import NotificationMixin
    resultado = 'aprovada' if ev.status == ev.APROVADA else 'reprovada'
    try:
        pessoas = adms_da_loja(ev, menos=user)
        NotificationMixin.create_notifications_for_users(
            users=pessoas,
            title=f'Organização de Loja: foto {"da loja" if ev.ambiente == ev.LOJA else "do estoque"} {resultado}',
            message=f'{ev.loja.name}, por {user.get_full_name() or user.username}.' + (f' Observação: {ev.motivo}' if ev.motivo else ''),
            notification_type='SYSTEM',
            related_url=f'/rotina-adm/guardiao/missoes/?mes={ev.competencia:%Y-%m}&loja={ev.loja_id}#organizacao')
        return len(pessoas)
    except Exception:  # noqa: BLE001 — a avaliação já está gravada e aparece na tela do ADM
        logger.warning('Missão Guardião: aviso da foto %s não saiu', ev.pk, exc_info=True)
        return 0
