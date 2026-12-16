"""A lista de contatos passada em 16/12/2026. Só entra se o módulo ainda estiver vazio."""
from django.db import migrations

from contatos_adm.carga import semear


class Migration(migrations.Migration):

    dependencies = [('contatos_adm', '0001_initial')]

    operations = [migrations.RunPython(lambda apps, _: semear(apps), migrations.RunPython.noop)]
