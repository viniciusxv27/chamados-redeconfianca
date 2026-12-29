"""De onde a venda veio (29/12/2026): lançada no portal ou trazida do Vivo GO. Só cria
colunas, com valor padrão no banco, e um índice."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('vendas', '0031_layout_da_abertura'),
    ]

    operations = [
        migrations.AddField(
            model_name='venda',
            name='origem',
            field=models.CharField(choices=[('PORTAL', 'Portal'), ('VIVOGO', 'Vivo GO')], db_default='PORTAL', default='PORTAL', max_length=8, verbose_name='Origem'),
        ),
        migrations.AddField(
            model_name='venda',
            name='id_vivogo',
            field=models.BigIntegerField(blank=True, null=True, unique=True, verbose_name='Nº da venda no Vivo GO'),
        ),
        migrations.AddField(
            model_name='venda',
            name='vendedor_nome',
            field=models.CharField(blank=True, db_default='', default='', max_length=150, verbose_name='Vendedor (sem cadastro)'),
        ),
        migrations.AddIndex(
            model_name='venda',
            index=models.Index(fields=['origem', 'data_venda'], name='venda_origem_data'),
        ),
    ]
