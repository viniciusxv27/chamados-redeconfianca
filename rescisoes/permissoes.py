"""Quem entra nas Rescisões e até onde vai.

- SUPERADMIN: tudo (lança, aprova, paga, configura prazos e escolhe as pessoas);
- DP: lança, edita, anexa documentos, envia para aprovação e encerra; vê todas;
- GESTOR aprovador: confere, aprova ou devolve — só as rescisões das lojas da sua alçada (sem lojas = todas);
- CONTAS_PAGAR: vê as que chegaram ao pagamento (e as seguintes), registra o pagamento com o comprovante
  ou devolve; não vê o salário;
- o resto: o módulo não existe (404).
"""
from django.db import DatabaseError, transaction


def e_superadmin(user) -> bool:
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN'))


def _acesso(user):
    if not hasattr(user, '_rescisoes_acesso'):
        from .models import AcessoRescisoes
        try:
            with transaction.atomic():
                acesso = AcessoRescisoes.objects.filter(user=user).first()
                if acesso is not None:
                    acesso._lojas = set(acesso.lojas.values_list('id', flat=True))
        except DatabaseError:
            acesso = None
        user._rescisoes_acesso = acesso
    return user._rescisoes_acesso


def papel(user):
    """'SUPERADMIN', 'DP', 'GESTOR', 'CONTAS_PAGAR' ou None."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return None
    if e_superadmin(user):
        return 'SUPERADMIN'
    acesso = _acesso(user)
    return acesso.papel if acesso else None


def pode_ver_modulo(user) -> bool:
    return papel(user) is not None


def e_dp(user) -> bool:
    return papel(user) in ('SUPERADMIN', 'DP')


def e_gestor(user) -> bool:
    return papel(user) in ('SUPERADMIN', 'GESTOR')


def e_contas_pagar(user) -> bool:
    return papel(user) in ('SUPERADMIN', 'CONTAS_PAGAR')


def ve_salario(user) -> bool:
    return papel(user) in ('SUPERADMIN', 'DP', 'GESTOR')


def lojas_do_gestor(user):
    """IDs das lojas da alçada do gestor; ``None`` = todas."""
    if papel(user) != 'GESTOR':
        return None
    lojas = _acesso(user)._lojas
    return lojas or None


def visiveis(user, qs=None):
    from .models import Rescisao as R
    qs = R.objects.all() if qs is None else qs
    p = papel(user)
    if p in ('SUPERADMIN', 'DP'):
        return qs
    if p == 'GESTOR':
        lojas = lojas_do_gestor(user)
        return qs.filter(filial_id__in=lojas) if lojas else qs
    if p == 'CONTAS_PAGAR':
        return qs.filter(status__in=(R.PAGAMENTO, R.FINALIZACAO, R.ENCERRADA))
    return qs.none()


def pode_ver(user, r) -> bool:
    return visiveis(user).filter(pk=r.pk).exists()


def pode_aprovar(user, r) -> bool:
    """Gestor da alçada da filial (ou SUPERADMIN)."""
    if not e_gestor(user):
        return False
    lojas = lojas_do_gestor(user)
    return lojas is None or r.filial_id in lojas


def pode_configurar(user) -> bool:
    return e_superadmin(user)
