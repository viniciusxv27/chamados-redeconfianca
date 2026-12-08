"""Quem vê o módulo de Advertências.

- **SUPERADMIN** — vê tudo, lança e é o único que diz quem mais gere (``GestorAdvertencias``);
- **gestores escolhidos pelo SUPERADMIN** (DP, área comercial) — veem tudo e lançam, mas não
  mexem na lista de gestores;
- **o resto** — não vê o módulo (404). O gestor da loja continua pedindo pelo chamado.
"""
from django.db import DatabaseError, transaction


def e_superadmin(user) -> bool:
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN'))


def e_gestor(user) -> bool:
    """Está na lista do SUPERADMIN? Guardado no usuário: o menu pergunta em toda página."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    if not hasattr(user, '_advertencias_gestor'):
        from .models import GestorAdvertencias
        try:
            # Savepoint: no servidor que ainda não rodou o migrate, a falha não estraga a página.
            with transaction.atomic():
                user._advertencias_gestor = GestorAdvertencias.objects.filter(user=user).exists()
        except DatabaseError:
            user._advertencias_gestor = False
    return user._advertencias_gestor


def pode_ver(user) -> bool:
    return e_superadmin(user) or e_gestor(user)


def pode_gerir_gestores(user) -> bool:
    return e_superadmin(user)
