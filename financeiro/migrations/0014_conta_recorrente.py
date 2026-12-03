from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('financeiro', '0013_titulo_numero'),
    ]

    operations = [
        migrations.AddField(
            model_name='despesarecorrente',
            name='lanca_titulo',
            field=models.BooleanField(db_default=False, default=False,
                                      verbose_name='Lança a conta a pagar sozinha todo mês'),
        ),
        migrations.AddField(
            model_name='despesarecorrente',
            name='titulo_modelo',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='+', to='financeiro.titulo', verbose_name='Título que originou'),
        ),
        migrations.AddField(
            model_name='despesarecorrente',
            name='lancado_ate',
            field=models.DateField(blank=True, null=True, verbose_name='Contas a pagar lançadas até (mês)'),
        ),
        migrations.AlterField(
            model_name='titulo',
            name='origem',
            field=models.CharField(choices=[('MANUAL', 'Manual'), ('NFE', 'Nota fiscal (SEFAZ)'),
                                            ('PISCOFINS', 'PIS/Cofins'), ('IMPORTACAO', 'Importação'),
                                            ('RECORRENTE', 'Recorrente (lançada sozinha)')],
                                   default='MANUAL', max_length=10, verbose_name='Origem'),
        ),
    ]
