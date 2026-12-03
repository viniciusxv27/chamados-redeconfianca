from django.db import migrations, models


def numerar_existentes(apps, schema_editor):
    """Numera os títulos que já existem, na ordem em que entraram; parcelas do mesmo lançamento dividem o número."""
    Titulo = apps.get_model('financeiro', 'Titulo')
    for tipo in ('PAGAR', 'RECEBER'):
        n, por_grupo, objs = 0, {}, []
        for pk, grupo in Titulo.objects.filter(tipo=tipo).order_by('criado_em', 'id').values_list('id', 'grupo'):
            if grupo not in por_grupo:
                n += 1
                por_grupo[grupo] = n
            objs.append(Titulo(pk=pk, numero=por_grupo[grupo]))
        Titulo.objects.bulk_update(objs, ['numero'], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ('financeiro', '0012_rateio_loja_digitada'),
    ]

    operations = [
        migrations.AddField(
            model_name='titulo',
            name='numero',
            field=models.PositiveIntegerField(blank=True, db_index=True, null=True, verbose_name='Nº'),
        ),
        migrations.RunPython(numerar_existentes, migrations.RunPython.noop),
    ]
