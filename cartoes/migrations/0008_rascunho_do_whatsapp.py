import cartoes.models
import core.storage
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cartoes', '0007_historico_do_cartao'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RascunhoGasto',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('telefone', models.CharField(blank=True, max_length=80, verbose_name='Responder para')),
                ('dados', models.JSONField(blank=True, default=dict, verbose_name='O que já foi lido')),
                ('comprovante', models.FileField(blank=True, null=True, storage=core.storage.MediaStorage(), upload_to=cartoes.models.upload_cartao_rascunho, verbose_name='Comprovante')),
                ('comprovante_tipo', models.CharField(blank=True, max_length=100)),
                ('status', models.CharField(choices=[('ABERTO', 'Aguardando informação'), ('CONCLUIDO', 'Chamado aberto'), ('CANCELADO', 'Cancelado'), ('EXPIRADO', 'Expirado')], default='ABERTO', max_length=10, verbose_name='Situação')),
                ('criado_em', models.DateTimeField(auto_now_add=True)),
                ('atualizado_em', models.DateTimeField(auto_now=True)),
                ('cartao', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='rascunhos', to='cartoes.cartao', verbose_name='Cartão')),
                ('gasto', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='cartoes.gasto', verbose_name='Gasto lançado')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='rascunhos_cartao', to=settings.AUTH_USER_MODEL, verbose_name='Quem mandou')),
            ],
            options={
                'verbose_name': 'Rascunho de gasto (WhatsApp)',
                'verbose_name_plural': 'Rascunhos de gasto (WhatsApp)',
                'ordering': ['-criado_em', '-id'],
                'indexes': [models.Index(fields=['user', 'status'], name='cartoes_rasc_user_status_idx')],
            },
        ),
    ]
