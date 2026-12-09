"""Filtros de acesso para o menu: {% if user|tem_acesso:'fornecedores' %}.

Uma pergunta só, respondida pelo gate de verdade de cada módulo (regra normal
OU liberação individual). Antes o menu repetia a regra por conta própria —
`group.name == "Gestores de Compras"` — e a liberação feita na tela do usuário
abria a view sem aparecer no menu.
"""
from django import template

from users.module_access import tem_acesso as _tem_acesso

register = template.Library()


@register.filter
def tem_acesso(user, chave):
    # O menu repete a mesma chave (até 3x na mesma página): uma ida ao gate por requisição,
    # e entre páginas o cache por página (core/cache_por_pagina.py): mudança de acesso,
    # grupo ou setor sobe a versão de 'acessos' e o menu é refeito na hora. As views
    # continuam perguntando ao gate de verdade (users.module_access.tem_acesso).
    from core.cache_por_pagina import guardado
    from core.desempenho import memo_da_requisicao
    return memo_da_requisicao(('tem_acesso', getattr(user, 'pk', None), chave),
                              lambda: guardado(user, f'tem:{chave}', lambda: _tem_acesso(user, chave)))


@register.filter
def sap_na_gestao(user):
    """O gerente de loja acha a Visão SAP em "Gestão Administrativa" (a da loja dele)."""
    try:
        from auditoria_sap.permissions import no_menu_da_gestao
        return no_menu_da_gestao(user)
    except Exception:  # noqa: BLE001 — menu nunca derruba a página
        return False


@register.filter
def sap_so_estoque(user):
    """Liberado só para o estoque SAP (sap.estoque): o menu leva direto ao /sap/estoque/."""
    try:
        from auditoria_sap.permissions import so_estoque
        return so_estoque(user)
    except Exception:  # noqa: BLE001 — menu nunca derruba a página
        return False
