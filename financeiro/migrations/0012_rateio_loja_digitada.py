from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('financeiro', '0011_forma_deposito'),
        ('users', '__first__'),
    ]

    operations = [
        migrations.AddField(
            model_name='rateiotitulo',
            name='loja_nome',
            field=models.CharField(blank=True, db_default='', default='', max_length=120, verbose_name='Loja (digitada)'),
        ),
        migrations.AlterField(
            model_name='rateiotitulo',
            name='loja',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                                    to='users.sector', verbose_name='Loja'),
        ),
    ]
