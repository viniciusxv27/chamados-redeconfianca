from .permissoes import pode_ver


def compras_menu(request):
    """Expõe ``orcamentos_compras_liberado`` ao base.html (item do menu)."""
    return {'orcamentos_compras_liberado': pode_ver(getattr(request, 'user', None))}
