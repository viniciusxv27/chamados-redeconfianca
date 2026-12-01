"""Arruma as Fibras gravadas com a linha de Seguro/SVA/Móvel da mesma venda (01/12/2026).

A releitura por número da venda pegava todas as linhas da venda no Vivo GO e a última sobrescrevia a
Fibra (pilar, plano, valor, serviço). Este comando relê essas vendas só com ``pilar = 'FIXA'`` e
regrava os campos do Vivo GO (status e agendamento não mudam). Sem ``--aplicar`` só mostra.

    python manage.py fibras_corrigir_pilar            # o que mudaria
    python manage.py fibras_corrigir_pilar --aplicar  # grava
"""
from collections import Counter

from django.core.management.base import BaseCommand
from django.db.models import Q

from fibras import services
from fibras.models import Fibra


class Command(BaseCommand):
    help = 'Relê no Vivo GO (só pilar FIXA) as Fibras gravadas com pilar de Seguro/SVA/Móvel.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Grava (sem isto, só mostra).')

    def handle(self, *args, **opts):
        erradas = list(Fibra.objects.exclude(Q(pilar__iexact='fixa')).only('id', 'numero_da_venda', 'pilar', 'servico_tecnico'))
        self.stdout.write(f'{len(erradas)} Fibra(s) com pilar diferente de Fixa: '
                          f'{dict(Counter(f.pilar or "(vazio)" for f in erradas))}')
        if not erradas:
            return
        linhas = services.linha_da_fibra_por_venda(
            services.fetch_fibras_por_venda([f.numero_da_venda for f in erradas]))
        tem_fixa = [f for f in erradas if f.numero_da_venda in linhas]
        sem_fixa = [f for f in erradas if f.numero_da_venda not in linhas]
        self.stdout.write(f'{len(tem_fixa)} têm a linha de Fixa no Vivo GO (serão corrigidas); '
                          f'{len(sem_fixa)} não têm (ficam como estão: confira à mão).')
        for f in sem_fixa[:30]:
            self.stdout.write(f'  sem Fixa no Vivo GO: venda {f.numero_da_venda} ({f.pilar} / {f.servico_tecnico})')
        if not opts['aplicar']:
            self.stdout.write('Nada gravado (use --aplicar).')
            return
        mudaram = services.atualizar_do_vivogo([f.pk for f in tem_fixa])
        self.stdout.write(self.style.SUCCESS(f'{mudaram} Fibra(s) regravada(s) com a linha de Fixa.'))
