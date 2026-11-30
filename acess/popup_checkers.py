"""Checker do portal_popups: no dia da transferência de loja, quem trata chamados no Acess faz a transferência.

A transferência é lançada no Quadro de HC e vira uma Solicitação (motivo "Transferência de loja") com o
dia em ``executar_em``. A partir desse dia, enquanto ela estiver aguardando, quem tem "Trata chamados"
no Acess (e a função "Concluir e reagendar chamados") fica preso no popup — o popup libera /acess/.

O checker roda em toda página de toda pessoa logada, então não consulta o banco a cada vez: as
transferências do dia em aberto ficam 15 s no cache local do processo (uma consulta por processo a cada
15 s, para todo mundo) e quem trata chamados, 60 s. Sem transferência do dia, ninguém mais paga nada.
"""
from django.core.cache import cache, caches
from django.utils import timezone

from portal_popups.checkers import register_popup_checker

CHAVE_PENDENTES = 'acess:popup_transferencia:pendentes'
CHAVE_QUEM_TRATA = 'acess:popup_transferencia:quem_trata'
SEGUNDOS_PENDENTES = 15
SEGUNDOS_QUEM_TRATA = 60


def _local():
    try:
        return caches['local']
    except Exception:  # noqa: BLE001 — sem cache "local" configurado
        return cache


def transferencias_do_dia_ids():
    """Ids das transferências aguardando com dia de execução até hoje (cache local de 15 s)."""
    local = _local()
    hoje = timezone.localdate().isoformat()
    achado = local.get(CHAVE_PENDENTES)
    if achado is None or achado.get('dia') != hoje:
        from .models import MOTIVO_TRANSFERENCIA, Solicitacao
        ids = list(Solicitacao.objects.filter(motivo=MOTIVO_TRANSFERENCIA, status=Solicitacao.ABERTA,
                                              executar_em__lte=timezone.localdate()).values_list('id', flat=True))
        achado = {'dia': hoje, 'ids': ids}
        local.set(CHAVE_PENDENTES, achado, SEGUNDOS_PENDENTES)
    return achado['ids']


def ids_de_quem_trata():
    """Quem tem "Trata chamados" ativo no Acess e pode concluir chamados (cache local de 60 s).

    O SUPERADMIN entra em ``trata_chamados`` sempre, mas nenhum popup prende o SUPERADMIN
    (portal_popups.context_processors): para ele o aviso fica no botão da home.
    """
    local = _local()
    ids = local.get(CHAVE_QUEM_TRATA)
    if ids is None:
        from .servicos import quem_trata_chamados
        ids = {u.id for u in quem_trata_chamados()}
        local.set(CHAVE_QUEM_TRATA, ids, SEGUNDOS_QUEM_TRATA)
    return ids


def limpar_cache():
    local = _local()
    local.delete(CHAVE_PENDENTES)
    local.delete(CHAVE_QUEM_TRATA)


@register_popup_checker('acess_transferencias_do_dia', 'Acess: transferências de loja do dia feitas (quem trata chamados)')
def transferencias_do_dia_feitas(user):
    """True (concluído) para quem não trata chamados e para todos quando não há transferência do dia em aberto."""
    if not getattr(user, 'is_authenticated', False):
        return True
    if not transferencias_do_dia_ids():
        return True
    return user.id not in ids_de_quem_trata()
