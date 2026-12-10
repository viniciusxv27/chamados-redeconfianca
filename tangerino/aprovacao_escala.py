"""Aprovação dos grupos de escala pela Diretoria (10/12/2026).

Pedido: "Alguém do setor Diretoria (4) deve aprovar a escala do grupo quando for criada, as que já estão devem ir
para aprovação. Deve aparecer um popup na home igual temos outros (independente de ser SUPERADMIN ou não)".

- Quem aprova: quem tem a Diretoria (setor 4) como setor principal. Ser SUPERADMIN não basta, e não é preciso.
- Todo grupo nasce PENDENTE (db_default; a migração 0030 pôs os que já existiam em pendente). Mudar os horários
  ou a loja de um aprovado, ou salvar de novo um recusado, volta para PENDENTE.
- Pendente continua valendo na escala da semana (não para a loja); o que trava é o envio para a Sólides.
- Popup na home como o de C$ para aprovar (prizes/aprovacao_cs.py): o gate de /popups/ não mostra nada ao
  SUPERADMIN, por isso este vem à parte, só na home e sempre pulável.
- Grupo sem loja (molde da Sólides) e grupo inativo não pedem aprovação.
"""
from django.db import transaction
from django.utils import timezone

SETOR_DIRETORIA_ID = 4


class AprovacaoInvalida(ValueError):
    pass


def e_diretoria(user):
    return bool(user and getattr(user, 'is_authenticated', False) and user.is_active
                and getattr(user, 'sector_id', None) == SETOR_DIRETORIA_ID)


def pendentes():
    from .models import ModeloEscala
    return ModeloEscala.objects.filter(aprovacao=ModeloEscala.PENDENTE, inativo=False, setor__isnull=False)


def popup_para(user):
    """{'quantidade', 'lojas'} do que esta pessoa da Diretoria tem para aprovar, ou None (erro também → None)."""
    try:
        if not e_diretoria(user):
            return None
        lojas = list(pendentes().values_list('setor__name', flat=True))
        if not lojas:
            return None
        return {'quantidade': len(lojas), 'lojas': sorted(set(lojas))}
    except Exception:
        return None


def _avisar(modelo, autor, titulo, mensagem):
    from django.urls import reverse

    from core.models import Notification
    destino = f"{reverse('tangerino:escala_grupos')}?loja={modelo.setor_id}" if modelo.setor_id else ''
    for uid in {modelo.criado_por_id, modelo.atualizado_por_id} - {None, autor.pk}:
        Notification.objects.create(user_id=uid, title=titulo[:200], message=mensagem, notification_type='SYSTEM',
                                    related_object_id=modelo.pk, related_url=destino or None)


def decidir(modelo, autor, aprovar, motivo=''):
    from .models import ModeloEscala
    if not e_diretoria(autor):
        raise AprovacaoInvalida('Só a Diretoria aprova a escala dos grupos.')
    motivo = ' '.join((motivo or '').split())[:300]
    if not aprovar and not motivo:
        raise AprovacaoInvalida('Escreva o motivo da recusa (vai para quem montou o grupo).')
    with transaction.atomic():
        modelo.aprovacao = ModeloEscala.APROVADA if aprovar else ModeloEscala.RECUSADA
        modelo.aprovacao_por = autor
        modelo.aprovacao_em = timezone.now()
        modelo.aprovacao_motivo = '' if aprovar else motivo
        modelo.save(update_fields=['aprovacao', 'aprovacao_por', 'aprovacao_em', 'aprovacao_motivo'])
        loja = modelo.setor.name if modelo.setor_id else 'sem loja'
        if aprovar:
            _avisar(modelo, autor, f'Escala aprovada: {modelo.nome}',
                    f'A Diretoria aprovou a escala do grupo "{modelo.nome}" ({loja}).')
        else:
            _avisar(modelo, autor, f'Escala recusada: {modelo.nome}',
                    f'A Diretoria recusou a escala do grupo "{modelo.nome}" ({loja}). Motivo: {motivo}. '
                    'Ajuste e salve o grupo para mandar de novo.')
    return modelo


def reabrir_se_preciso(modelo, assinatura_antes, setor_antes):
    """Depois de salvar pelo formulário: volta para PENDENTE se precisar. Devolve True se voltou."""
    from . import modelos_escala
    from .models import ModeloEscala
    if modelo.aprovacao == ModeloEscala.PENDENTE:
        return False
    mudou = (modelo.aprovacao == ModeloEscala.RECUSADA or setor_antes != modelo.setor_id
             or assinatura_antes != modelos_escala.assinatura(modelo))
    if not mudou:
        return False
    modelo.aprovacao = ModeloEscala.PENDENTE
    modelo.aprovacao_motivo = ''
    modelo.save(update_fields=['aprovacao', 'aprovacao_motivo'])
    return True


def trava_da_solides(modelo):
    """Mensagem se o grupo ainda não pode ir para a Sólides; '' se pode."""
    from .models import ModeloEscala
    if modelo.setor_id and modelo.aprovacao != ModeloEscala.APROVADA:
        return ('Este grupo ainda não foi aprovado pela Diretoria: a escala só vai para a Sólides depois da '
                'aprovação.')
    return ''
