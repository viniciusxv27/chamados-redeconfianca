"""Aviso no WhatsApp do acompanhamento (21/12/2026): último status avisado. O que já existe fica marcado como avisado
(com o status de hoje) para o grupo não receber de uma vez as vendas que já estavam lá."""
from django.db import migrations, models
from django.db.models import OuterRef, Subquery
from django.utils import timezone


def marcar(apps, schema_editor):
    A = apps.get_model('fibras', 'AcompanhamentoFibra')
    Fibra = apps.get_model('fibras', 'Fibra')
    A.objects.filter(status_avisado='').update(
        status_avisado=Subquery(Fibra.objects.filter(pk=OuterRef('fibra_id')).values('status')[:1]),
        avisado_em=timezone.now())


class Migration(migrations.Migration):

    dependencies = [
        ('fibras', '0011_acompanhamento_canceladas'),
    ]

    operations = [
        migrations.AddField(
            model_name='acompanhamentofibra',
            name='status_avisado',
            field=models.CharField(blank=True, db_default='', default='', max_length=30,
                                   verbose_name='Último status avisado no WhatsApp'),
        ),
        migrations.AddField(
            model_name='acompanhamentofibra',
            name='avisado_em',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Avisado no WhatsApp em'),
        ),
        migrations.RunPython(marcar, migrations.RunPython.noop),
    ]
