"""Checker do portal_popups: quem começou uma contagem LVUT por bipagem só sai dela finalizando (30/11/2026).

O popup (semeado por rotina_adm/0007, bloqueio ALWAYS) libera /rotina-adm/lvut/ — a contagem, os bips e o
finalizar — e trava o resto do portal enquanto a pessoa tiver contagem aberta. Fail-open como todo checker;
o SUPERADMIN nunca fica preso (regra do gate).
"""
from portal_popups.checkers import register_popup_checker


@register_popup_checker('rotina_adm_contagem_lvut_aberta', 'Rotina ADM: contagem LVUT começada foi finalizada')
def contagem_lvut_finalizada(user):
    from .lvut import ids_com_contagem_aberta
    return user.id not in ids_com_contagem_aberta()
