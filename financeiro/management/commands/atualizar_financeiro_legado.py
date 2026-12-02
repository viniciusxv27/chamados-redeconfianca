"""Atualiza contas a pagar e a receber com relatórios mais novos do sistema antigo, sem apagar nada.

    manage.py atualizar_financeiro_legado --pagar A.csv --receber B.csv            # ensaio (desfaz)
    manage.py atualizar_financeiro_legado --pagar A.csv --receber B.csv --aplicar  # grava

Já existe (Nº do movimento + vencimento): ganha a baixa se agora está pago/recebido e o valor novo se segue
em aberto sem baixa. Não existe: é criado (com a baixa, se já pago/recebido).
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from financeiro import auditoria, carga_legado
from financeiro.importacao_titulos import decodificar


class Ensaio(Exception):
    pass


class Command(BaseCommand):
    help = 'Atualiza a pagar e a receber com relatórios mais novos do sistema antigo (sem apagar).'

    def add_arguments(self, parser):
        parser.add_argument('--pagar', default='')
        parser.add_argument('--receber', default='')
        parser.add_argument('--aplicar', action='store_true')

    def handle(self, *args, **o):
        try:
            with transaction.atomic():
                partes = []
                if o['pagar']:
                    novos, planos, sem_loja, rej = carga_legado.itens_pagar(decodificar(open(o['pagar'], 'rb').read()),
                                                                            pular_existentes=False)
                    r = carga_legado.atualizar(novos, planos, 'PAGAR')
                    self.stdout.write(f'A pagar: {dict(r)}' + (f' | fora: {len(rej)} {rej[:3]}' if rej else ''))
                    partes.append(f'a pagar {r["novos"]} novos, {r["baixa_nova"]} pagos agora')
                if o['receber']:
                    novos, planos, sem_loja, rej = carga_legado.itens_receber(decodificar(open(o['receber'], 'rb').read()))
                    r = carga_legado.atualizar(novos, planos, 'RECEBER')
                    motivos = {}
                    for _n, m in rej:
                        motivos[m] = motivos.get(m, 0) + 1
                    self.stdout.write(f'A receber: {dict(r)}' + (f' | fora: {motivos}' if rej else ''))
                    partes.append(f'a receber {r["novos"]} novos, {r["baixa_nova"]} recebidos agora')
                if not o['aplicar']:
                    raise Ensaio()
                auditoria.registrar(None, 'IMPORTAR', 'Atualização pelos relatórios do sistema antigo: ' + '; '.join(partes),
                                    area='pagar')
        except Ensaio:
            self.stdout.write(self.style.WARNING('Ensaio: nada foi gravado (use --aplicar).'))
            return
        self.stdout.write(self.style.SUCCESS('Atualização gravada.'))
