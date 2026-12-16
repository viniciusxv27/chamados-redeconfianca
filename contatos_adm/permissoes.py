"""Todo logado vê. Editam o SUPERADMIN e quem ele escolher; a lista de gestores é só do SUPERADMIN."""
from .models import GestorContatos


def e_superadmin(user):
    return bool(user.is_authenticated and (user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN'))


def pode_editar(user):
    return e_superadmin(user) or (user.is_authenticated and GestorContatos.objects.filter(user=user).exists())
