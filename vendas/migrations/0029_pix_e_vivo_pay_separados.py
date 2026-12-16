"""Pix e Vivo Pay voltam a ser formas separadas (16/12/2026).

Enquanto foram uma opção só ("Pix/Vivo Pay"), o número do contrato era o que dizia que a parte foi no Vivo Pay:
quem tem contrato passa para a forma Vivo Pay. Sem contrato continua Pix.
"""
from django.db import migrations, models

FORMAS = [('CARTAO', 'Cartão de crédito'), ('DEBITO', 'Cartão de débito'), ('PIX', 'Pix'), ('VIVO_PAY', 'Vivo Pay'),
          ('DINHEIRO', 'Dinheiro'), ('AGORACRED', 'Agora Cred')]


def separar(apps, schema_editor):
    Pagamento, Venda = apps.get_model('vendas', 'PagamentoVenda'), apps.get_model('vendas', 'Venda')
    qs = Pagamento.objects.filter(forma='PIX').exclude(contrato='')
    vendas = set(qs.values_list('venda_id', flat=True))
    qs.update(forma='VIVO_PAY')
    for pk in vendas:
        formas = set(Pagamento.objects.filter(venda_id=pk).values_list('forma', flat=True))
        Venda.objects.filter(pk=pk).update(forma_pagamento=formas.pop() if len(formas) == 1 else 'MISTO')


class Migration(migrations.Migration):

    dependencies = [
        ('vendas', '0028_contrato_do_pagamento'),
    ]

    operations = [
        migrations.AlterField(
            model_name='pagamentovenda', name='forma',
            field=models.CharField(choices=FORMAS, max_length=10, verbose_name='Forma'),
        ),
        migrations.AlterField(
            model_name='venda', name='forma_pagamento',
            field=models.CharField(blank=True, choices=[*FORMAS, ('MISTO', 'Mais de uma')], db_default='', default='',
                                   max_length=10, verbose_name='Forma de pagamento'),
        ),
        migrations.RunPython(separar, migrations.RunPython.noop),
    ]
