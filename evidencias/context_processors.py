from .permissoes import e_gestor


def evidencias_menu(request):
    """Item "Evidências" do menu: quem já teve evidência pedida e quem gerencia, com o que falta para cada um."""
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated):
        return {}
    try:
        from .models import Pedido
        meus = list(Pedido.objects.filter(colaborador=user).values_list('status', flat=True))
        gestor = e_gestor(user)
        pendentes = sum(s in Pedido.A_ENVIAR for s in meus)
        if gestor:
            pendentes += Pedido.objects.filter(status=Pedido.EM_ANALISE, colaborador__is_active=True).exclude(
                colaborador=user).count()
        return {'evidencias_liberado': gestor or bool(meus), 'evidencias_pendentes': pendentes}
    except Exception:  # noqa: BLE001 — tabela ainda não migrada noutro servidor
        return {'evidencias_liberado': False, 'evidencias_pendentes': 0}
