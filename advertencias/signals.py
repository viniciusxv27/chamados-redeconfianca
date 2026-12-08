"""O chamado puxa a advertência: abriu na categoria disciplinar falando em advertência, ela nasce;
anexou documento, o status anda. Qualquer erro aqui vai para o log — nunca derruba o chamado."""
import logging

from django.db import DatabaseError, transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)


@receiver(post_save, sender='tickets.Ticket')
def chamado_salvo(sender, instance, created, raw=False, **kwargs):
    if raw or getattr(instance, '_advertencia_pronta', False):
        return
    try:
        from . import servicos
        if not instance.category_id or instance.category_id not in servicos.categorias_disciplinares():
            return
        with transaction.atomic():
            servicos.importar_chamado(instance)
    except (DatabaseError, Exception):  # noqa: BLE001
        logger.exception('Advertências: não deu para ligar o chamado #%s', instance.pk)


@receiver(post_save, sender='tickets.TicketAttachment')
def anexo_salvo(sender, instance, created, raw=False, **kwargs):
    if raw or not created or getattr(instance, '_advertencia_manual', False):
        return
    try:
        from .models import Advertencia
        with transaction.atomic():
            adv = Advertencia.objects.select_related('ticket').filter(ticket_id=instance.ticket_id).first()
            if adv:
                from . import servicos
                servicos.atualizar_pelos_anexos(adv)
    except (DatabaseError, Exception):  # noqa: BLE001
        logger.exception('Advertências: não deu para atualizar pelo anexo %s', instance.pk)
