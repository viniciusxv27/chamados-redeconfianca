"""O rastro começa com o que já havia: o último voto de cada pessoa e a resposta em vigor de cada pedido (sem a origem)."""
from django.db import migrations


def copiar(apps, _schema_editor):
    pega = lambda m: apps.get_model('orcamentos_compras', m).objects  # noqa: E731
    Resposta = apps.get_model('orcamentos_compras', 'RespostaCompra')

    def nome(u):
        return (f'{u.first_name} {u.last_name}'.strip() or u.email)[:200] if u else ''
    novas = [Resposta(pedido_id=v.pedido_id, user_id=v.user_id, nome=nome(v.user), tipo='VOTO', resposta=v.resposta, opcao_id=v.opcao_id,
                      fornecedor=v.opcao.fornecedor if v.opcao else '', comentario=v.comentario, em=v.em)
             for v in pega('Voto').select_related('user', 'opcao')]
    novas += [Resposta(pedido_id=p.pk, user_id=p.decidido_por_id, nome=nome(p.decidido_por), tipo='DEFINITIVA', resposta=p.status,
                       opcao_id=p.opcao_aprovada_id, fornecedor=p.opcao_aprovada.fornecedor if p.opcao_aprovada else '',
                       comentario=p.decisao_obs, em=p.decidido_em)
              for p in pega('PedidoCompra').exclude(status='PENDENTE').filter(decidido_em__isnull=False).select_related('decidido_por', 'opcao_aprovada')]
    Resposta.objects.bulk_create(novas)


class Migration(migrations.Migration):

    dependencies = [('orcamentos_compras', '0004_anexos_e_rastro')]

    operations = [migrations.RunPython(copiar, migrations.RunPython.noop)]
