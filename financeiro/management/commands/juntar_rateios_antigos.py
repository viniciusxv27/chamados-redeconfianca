"""Junta os títulos que o rateio antigo (até 30/11/2026) dividiu em vários — "… (rateio — Loja X)" —
de volta numa despesa só, com a divisão das lojas guardada em RateioTitulo.

O rateio antigo deixava o título original com a parte da 1ª loja e criava um título por loja.
Aqui: o original (o mais antigo do grupo) volta a ter o valor total e a descrição sem o sufixo,
recebe as linhas do rateio, e os outros (em aberto e sem baixa) são apagados.

Sem --aplicar só mostra o que faria. Grupos com baixa ou fora de "em aberto" ficam de fora.
"""
import json
import re

from django.core.management.base import BaseCommand
from django.db import transaction

from financeiro import auditoria
from financeiro.models import RateioTitulo, Titulo

SUFIXO = re.compile(r'\s*\(rateio[^)]*—\s*(?P<loja>[^)]+)\)\s*$')


def grupos_antigos():
    grupos = {}
    for t in Titulo.objects.filter(descricao__contains='(rateio').select_related('loja').order_by('id'):
        if not SUFIXO.search(t.descricao):
            continue
        base = SUFIXO.sub('', t.descricao).strip()
        chave = (base, t.tipo, t.pessoa_documento, t.vencimento, t.parcela, t.parcelas, t.numero_documento)
        grupos.setdefault(chave, []).append(t)
    return {k: v for k, v in grupos.items() if len(v) > 1}


class Command(BaseCommand):
    help = 'Junta os títulos divididos pelo rateio antigo numa despesa só (com a divisão das lojas).'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='grava (sem isto, só mostra)')
        parser.add_argument('--backup', default='', help='arquivo JSON com os títulos como estavam')

    def handle(self, *args, **opcoes):
        grupos = grupos_antigos()
        if not grupos:
            self.stdout.write('Nenhum rateio antigo para juntar.')
            return
        copia = []
        for (base, *_resto), titulos in grupos.items():
            problemas = [t.pk for t in titulos if t.status != 'ABERTO' or t.valor_baixado or t.baixas.exists()]
            total = sum(t.valor for t in titulos)
            original = titulos[0]
            self.stdout.write(f'{base}: {len(titulos)} títulos, total R$ {total} → fica o #{original.pk}'
                              + (f' — PULADO (com baixa ou fechado: {problemas})' if problemas else ''))
            copia.append([{'id': t.pk, 'descricao': t.descricao, 'loja': t.loja_id, 'valor': str(t.valor),
                           'status': t.status, 'observacao': t.observacao} for t in titulos])
            if problemas or not opcoes['aplicar']:
                continue
            with transaction.atomic():
                por_loja = {}
                for t in titulos:
                    por_loja[t.loja_id] = por_loja.get(t.loja_id, 0) + t.valor
                original = Titulo.objects.select_for_update().get(pk=original.pk)
                original.descricao = base[:200]
                original.valor = total
                original.observacao = re.sub(r'\n?Rateio de R\$ [^\n]*', '', original.observacao or '').strip()
                original.loja_id = max(por_loja.items(), key=lambda x: x[1])[0]
                original.save()
                RateioTitulo.objects.filter(titulo=original).delete()
                RateioTitulo.objects.bulk_create([RateioTitulo(titulo=original, loja_id=l, valor=v) for l, v in por_loja.items()])
                outros = [t.pk for t in titulos[1:]]
                Titulo.objects.filter(pk__in=outros).delete()
                auditoria.registrar(None, 'EDITAR', f'Rateio antigo juntado numa despesa só: {base} (R$ {total}, '
                                    f'{len(por_loja)} lojas; apagados os títulos {outros})', area='pagar' if original.tipo == 'PAGAR' else 'receber',
                                    obj=original, valor=total)
            self.stdout.write(self.style.SUCCESS(f'  juntado no #{original.pk}'))
        if opcoes['backup']:
            with open(opcoes['backup'], 'w') as f:
                json.dump(copia, f, ensure_ascii=False, indent=1)
            self.stdout.write(f'Backup em {opcoes["backup"]}')
