"""Os modelos de texto das categorias viram formulários (13/12/2026).

Grava os campos de tickets.formularios.MODELOS nas categorias (casadas por setor + nome, sem acento)
que ainda não têm campo nenhum e liga o formulário. Categoria sem modelo pronto continua no texto
livre. Desfazer apaga só os campos sem resposta e volta as categorias para o texto livre.
"""
from django.db import migrations


def aplicar(apps, schema_editor):
    from tickets.formularios import aplicar_modelos
    aplicar_modelos(apps.get_model('tickets', 'Category'), apps.get_model('tickets', 'CampoFormulario'))


def desfazer(apps, schema_editor):
    Category = apps.get_model('tickets', 'Category')
    CampoFormulario = apps.get_model('tickets', 'CampoFormulario')
    CampoFormulario.objects.filter(respostas__isnull=True).delete()
    Category.objects.filter(usar_formulario=True).update(usar_formulario=False)


class Migration(migrations.Migration):

    dependencies = [
        ('tickets', '0016_formulario_abertura'),
    ]

    operations = [
        migrations.RunPython(aplicar, desfazer),
    ]
