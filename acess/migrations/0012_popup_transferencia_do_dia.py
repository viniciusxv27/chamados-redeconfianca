"""Popup bloqueante: no dia da transferência de loja (lançada no Quadro de HC), quem trata chamados
no Acess precisa fazer a transferência e concluir o pedido em Solicitações.

O alvo fica no checker 'acess_transferencias_do_dia' (acess/popup_checkers.py): devolve "concluído"
para quem não trata chamados e para todos quando não há transferência do dia em aberto. Fail-open,
como todo checker. action_url='/acess/' libera o Acess inteiro (ficha, chamados, solicitações).
Pode ser desligado em /popups/.
"""
from django.db import migrations

CHAVE = 'acess_transferencias_do_dia'


def criar(apps, schema_editor):
    PortalPopup = apps.get_model('portal_popups', 'PortalPopup')
    if PortalPopup.objects.filter(external_check_key=CHAVE).exists():
        return
    PortalPopup.objects.create(
        title='Transferência de loja para fazer hoje',
        message=('Hoje tem colaborador mudando de loja pelo Quadro de HC. Abra o Acess, faça a transferência '
                 'em Solicitações e conclua o pedido. Assim que não houver transferência do dia em aberto, '
                 'o portal é liberado.'),
        icon='fas fa-people-arrows',
        color='amber',
        completion_mode='EXTERNAL',
        action_url='/acess/',
        action_label='Abrir o Acess',
        external_check_key=CHAVE,
        target_all=True,
        target_hierarchies=[],
        blocking_mode='ALWAYS',
        is_active=True,
        order=15,
    )


def remover(apps, schema_editor):
    apps.get_model('portal_popups', 'PortalPopup').objects.filter(external_check_key=CHAVE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('acess', '0011_solicitacao_transferencia_hc'),
        ('portal_popups', '0002_seed_climate_popup'),
    ]

    operations = [migrations.RunPython(criar, remover)]
