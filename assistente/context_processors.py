"""Número de novidades não lidas do Conteúdos Vivo / Trade Marketing no menu fixo (21/12/2026).

Guardado 60 s por pessoa (core.menus.assistente__novidades_menu).
"""


def novidades_menu(request):
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated):
        return {}
    try:
        from django.db import transaction

        from .robo_conteudos import nao_lidas
        with transaction.atomic():           # consulta que falha não estraga a transação da página
            return {'novidades_nao_lidas': nao_lidas(user)}
    except Exception:  # noqa: BLE001 — o menu nunca quebra a página (tabela ainda sem migração, por exemplo)
        return {'novidades_nao_lidas': 0}
