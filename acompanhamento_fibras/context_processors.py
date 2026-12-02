from .permissoes import pode_ver


def acompanhamento_fibras_menu(request):
    """Item do menu. Sem consulta para quem não é SUPERADMIN nem gerente; o gerente lê a liberação do Redis."""
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated):
        return {}
    try:
        return {'acomp_fibras_liberado': pode_ver(user)}
    except Exception:  # noqa: BLE001 — o menu nunca derruba a página
        return {'acomp_fibras_liberado': False}
