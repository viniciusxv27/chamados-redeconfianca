"""Os "Ajustes manuais de saldo" feitos no /contas-a-pagar/ saem do Financeiro (08/12/2026).

Pedido: "em /financeiro/bancos/ e /financeiro/bancos/{id} não deve contar os ajustes manuais de
"Contas a Pagar", só conta em /contas-a-pagar/".

Cada movimento origem SALDO lançado pela tela /contas-a-pagar/saldo/ (a rota fica no LogFinanceiro)
vira um AjusteSaldo do Contas a Pagar e é marcado como estornado no Financeiro — não se apaga: o
extrato da conta continua mostrando que ele existiu. O saldo no /contas-a-pagar/ não muda (saldo do
Financeiro + os ajustes daqui); o do Financeiro volta a ser só o dos lançamentos de lá. Os ajustes
feitos no próprio Financeiro (/financeiro/bancos/{id}/saldo/) ficam onde estão.

Desfazer: os movimentos voltam a valer e os AjusteSaldo trazidos daqui são apagados.
"""
import re
from decimal import Decimal, InvalidOperation

from django.db import migrations

ROTA = '/contas-a-pagar/'


def _dec(v):
    try:
        return Decimal(str(v))
    except (InvalidOperation, TypeError, ValueError):
        return None


def mover(apps, schema_editor):
    Movimento = apps.get_model('financeiro', 'MovimentoBancario')
    Log = apps.get_model('financeiro', 'LogFinanceiro')
    Ajuste = apps.get_model('contas_pagar', 'AjusteSaldo')
    for mov in Movimento.objects.filter(origem='SALDO', estornado=False).order_by('data', 'id'):
        log = (Log.objects.filter(objeto_tipo='movimentobancario', objeto_id=str(mov.pk), rota__startswith=ROTA)
               .order_by('id').first())
        if log is None:
            continue
        antes = _dec((log.antes or {}).get('saldo'))
        depois = _dec((log.depois or {}).get('saldo'))
        if antes is None or depois is None:
            antes, depois = Decimal('0.00'), mov.valor
        m = re.search(r' — (.+)$', mov.descricao or '')
        Ajuste.objects.create(conta_id=mov.conta_id, data=mov.data, valor=mov.valor, saldo_antes=antes,
                              saldo_depois=depois, motivo=(m.group(1) if m else '')[:255],
                              movimento_antigo=mov.pk, criado_por_id=mov.criado_por_id)
        Movimento.objects.filter(pk=mov.pk).update(estornado=True)


def voltar(apps, schema_editor):
    Movimento = apps.get_model('financeiro', 'MovimentoBancario')
    Ajuste = apps.get_model('contas_pagar', 'AjusteSaldo')
    trazidos = Ajuste.objects.filter(movimento_antigo__isnull=False)
    Movimento.objects.filter(pk__in=list(trazidos.values_list('movimento_antigo', flat=True))).update(estornado=False)
    trazidos.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('contas_pagar', '0006_ajuste_saldo'),
        ('financeiro', '0016_titulo_numero_chamado'),
    ]

    operations = [migrations.RunPython(mover, voltar)]
