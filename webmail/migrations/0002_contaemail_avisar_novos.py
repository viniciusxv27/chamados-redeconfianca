from django.db import migrations, models


class Migration(migrations.Migration):
    """Aviso de e-mail novo (push). db_default: os outros servidores rodam o código antigo no mesmo banco."""

    dependencies = [
        ('webmail', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='contaemail',
            name='avisar_novos',
            field=models.BooleanField(
                db_default=True, default=True, verbose_name='Avisar e-mail novo',
                help_text='Push no celular e no computador quando chega e-mail na caixa de entrada.'),
        ),
    ]
