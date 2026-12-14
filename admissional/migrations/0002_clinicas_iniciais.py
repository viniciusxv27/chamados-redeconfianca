"""As 4 clínicas conveniadas, só com nome e cidade: endereço, telefone e horário ficam
para o RH preencher em /users/manage/admissional/clinicas/ (os modelos reais não vieram)."""
from django.db import migrations

CLINICAS = [
    ('Clínica conveniada - Serra', 'Serra', 1),
    ('Clínica conveniada - Vitória', 'Vitória', 2),
    ('Clínica conveniada - Cariacica', 'Cariacica', 3),
    ('Clínica conveniada - Vila Velha', 'Vila Velha', 4),
]


def semear(apps, schema_editor):
    Clinica = apps.get_model('admissional', 'ClinicaConveniada')
    for nome, cidade, ordem in CLINICAS:
        if not Clinica.objects.filter(cidade=cidade).exists():
            Clinica.objects.create(nome=nome, cidade=cidade, ordem=ordem)


def desfazer(apps, schema_editor):
    Clinica = apps.get_model('admissional', 'ClinicaConveniada')
    Clinica.objects.filter(nome__in=[n for n, _, _ in CLINICAS], endereco='', telefone='', guias__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [('admissional', '0001_initial')]

    operations = [migrations.RunPython(semear, desfazer)]
