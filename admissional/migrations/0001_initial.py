import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ClinicaConveniada',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nome', models.CharField(max_length=150)),
                ('cidade', models.CharField(help_text='Cidade da clínica (usada para sugerir pela cidade do colaborador).', max_length=80)),
                ('bairros_atendidos', models.TextField(blank=True, default='', help_text='Bairros (ou cidades vizinhas) que vão para esta clínica, um por linha ou separados por vírgula.')),
                ('endereco', models.CharField(blank=True, default='', max_length=255, verbose_name='Endereço')),
                ('telefone', models.CharField(blank=True, default='', max_length=40)),
                ('horario', models.CharField(blank=True, default='', max_length=150, verbose_name='Horário de atendimento')),
                ('exames', models.TextField(blank=True, default='Exame clínico ocupacional (ASO)', help_text='Um exame por linha. Vem preenchido na guia e pode ser mudado na hora.', verbose_name='Exames solicitados (padrão)')),
                ('observacoes', models.TextField(blank=True, default='', help_text='Orientações que saem na guia (ex.: jejum, documentos a levar).', verbose_name='Observações / texto do modelo')),
                ('ativa', models.BooleanField(default=True)),
                ('ordem', models.PositiveSmallIntegerField(default=0)),
                ('atualizada_em', models.DateTimeField(auto_now=True)),
                ('atualizada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Clínica conveniada',
                'verbose_name_plural': 'Clínicas conveniadas',
                'ordering': ['ordem', 'nome'],
            },
        ),
        migrations.CreateModel(
            name='GuiaExameAdmissional',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('clinica_nome', models.CharField(max_length=150)),
                ('data_comparecimento', models.DateField()),
                ('hora_comparecimento', models.TimeField(blank=True, null=True)),
                ('tipo_exame', models.CharField(default='Admissional', max_length=40)),
                ('dados', models.JSONField(default=dict)),
                ('emitida_em', models.DateTimeField(auto_now_add=True)),
                ('clinica', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='guias', to='admissional.clinicaconveniada')),
                ('colaborador', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='guias_exame_admissional', to=settings.AUTH_USER_MODEL)),
                ('emitida_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Guia de exame admissional',
                'verbose_name_plural': 'Guias de exame admissional',
                'ordering': ['-emitida_em'],
            },
        ),
        migrations.CreateModel(
            name='OpcaoCadastroOculta',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('campo', models.CharField(choices=[('EMPRESA', 'Empresa de contratação'), ('CARGO', 'Cargo')], max_length=10)),
                ('chave', models.CharField(help_text='Nome normalizado (sem acento, minúsculo).', max_length=160)),
                ('nome', models.CharField(max_length=160)),
                ('ocultada_em', models.DateTimeField(auto_now_add=True)),
                ('ocultada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Sugestão oculta do cadastro',
                'verbose_name_plural': 'Sugestões ocultas do cadastro',
                'constraints': [models.UniqueConstraint(fields=('campo', 'chave'), name='admissional_oculta_unica')],
            },
        ),
    ]
