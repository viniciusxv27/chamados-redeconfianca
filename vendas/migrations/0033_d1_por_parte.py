"""Auditoria D-1 com uma conferência para os serviços e outra para os produtos da venda (02/01/2027).

Cria a coluna da parte e troca a regra "uma por venda" por "uma por venda e parte". A conferência feita antes valia para a
venda inteira: fica na parte que a venda tem; se tem as duas, é dividida, cada correção na parte do item dela.
"""
import django.db.models.deletion
from django.db import migrations, models


def dividir(apps, _editor):
    Verificacao = apps.get_model('vendas', 'VerificacaoD1')
    Produto, Servico = apps.get_model('vendas', 'VendaProduto'), apps.get_model('vendas', 'VendaServico')
    for v in Verificacao.objects.all():
        if not Produto.objects.filter(venda_id=v.venda_id).exists():
            continue
        if not Servico.objects.filter(venda_id=v.venda_id).exists():
            v.parte = 'PRODUTOS'
            v.save(update_fields=['parte'])
            continue
        dos_produtos = [c for c in v.correcoes if str(c.get('item', ''))[:1] == 'P']
        outras = [c for c in v.correcoes if c not in dos_produtos]
        # A contestação aponta para a conferência original: ela fica com a parte que foi corrigida.
        fica, sai = (('PRODUTOS', dos_produtos), ('SERVICOS', outras)) if dos_produtos and not outras else (
            ('SERVICOS', outras), ('PRODUTOS', dos_produtos))
        status = 'DIVERGENTE' if sai[1] or v.status == 'DIVERGENTE' and not v.correcoes else 'CONFORME'
        v.parte, v.correcoes = fica
        v.save(update_fields=['parte', 'correcoes'])
        Verificacao.objects.create(venda_id=v.venda_id, parte=sai[0], correcoes=sai[1], status=status, revertida=v.revertida and bool(sai[1]),
                                   observacao=v.observacao if status == 'DIVERGENTE' else '',
                                   verificado_por_id=v.verificado_por_id, verificado_em=v.verificado_em)


class Migration(migrations.Migration):

    dependencies = [
        ('vendas', '0032_venda_origem_vivogo'),
    ]

    operations = [
        migrations.AddField(
            model_name='verificacaod1',
            name='parte',
            field=models.CharField(choices=[('SERVICOS', 'Serviços'), ('PRODUTOS', 'Produtos')], db_default='SERVICOS', default='SERVICOS', max_length=8),
        ),
        migrations.AlterField(
            model_name='verificacaod1',
            name='venda',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='verificacoes_d1', to='vendas.venda'),
        ),
        migrations.AddConstraint(
            model_name='verificacaod1',
            constraint=models.UniqueConstraint(fields=('venda', 'parte'), name='verificacao_d1_por_parte'),
        ),
        migrations.RunPython(dividir, migrations.RunPython.noop),
    ]
