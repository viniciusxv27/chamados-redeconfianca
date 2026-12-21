from django.db import migrations, models


class Migration(migrations.Migration):
    """Espelho do Conteúdos Vivo em /assistente/novidades/: a matéria em HTML limpo (21/12/2026)."""

    dependencies = [
        ('assistente', '0006_anexos_do_chat'),
    ]

    operations = [
        migrations.AddField(
            model_name='itemconteudo',
            name='html',
            field=models.TextField(blank=True, db_default='', default='',
                                   verbose_name='Matéria em HTML limpo (o espelho em /assistente/novidades/)'),
        ),
    ]
