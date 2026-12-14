"""Quem entra nos Orçamentos de Compras.

- SUPERADMIN: tudo (lança, responde, escolhe o grupo e as pessoas);
- GESTOR (escolhido pelo SUPERADMIN): lança pedidos, reenvia pelo sininho e comenta;
- DIRETORIA (escolhida pelo SUPERADMIN): vota, dá a resposta definitiva e comenta;
- o resto: o módulo não existe (404).
"""
from django.db import DatabaseError, transaction


def e_superadmin(user) -> bool:
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN'))


def papel(user):
    """'SUPERADMIN', 'GESTOR', 'DIRETORIA' ou None (guardado no usuário: o menu pergunta em toda página)."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return None
    if e_superadmin(user):
        return 'SUPERADMIN'
    if not hasattr(user, '_compras_papel'):
        from .models import AcessoCompras
        try:
            with transaction.atomic():
                user._compras_papel = AcessoCompras.objects.filter(user=user).values_list('papel', flat=True).first()
        except DatabaseError:
            user._compras_papel = None
    return user._compras_papel


def pode_ver(user) -> bool:
    return papel(user) is not None


def pode_lancar(user) -> bool:
    return papel(user) in ('SUPERADMIN', 'GESTOR')


def pode_responder(user) -> bool:
    return papel(user) in ('SUPERADMIN', 'DIRETORIA')


def pode_configurar(user) -> bool:
    return e_superadmin(user)
