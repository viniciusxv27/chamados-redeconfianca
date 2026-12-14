from .permissoes import pode_ver_modulo


def rescisoes_menu(request):
    """Expõe ``rescisoes_liberado`` ao base.html (item do menu)."""
    return {'rescisoes_liberado': pode_ver_modulo(getattr(request, 'user', None))}
