from .permissoes import pode_ver


def advertencias_menu(request):
    """Expõe ``advertencias_liberado`` ao base.html (item do menu)."""
    return {'advertencias_liberado': pode_ver(getattr(request, 'user', None))}
