"""Limpa títulos/baixas/movimentos, zera os saldos e recarrega o Financeiro dos relatórios do sistema antigo.

    manage.py recarregar_financeiro_legado --pagar A.csv --receber B.csv --banco C.csv            # ensaio (desfaz tudo)
    manage.py recarregar_financeiro_legado ... --aplicar --backup copia.json                       # grava

Sem --aplicar faz tudo numa transação e desfaz no fim: serve de ensaio com os números reais.
Com --aplicar, a cópia (--backup, obrigatória) é gravada antes de apagar qualquer coisa.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from financeiro import auditoria, carga_legado
from financeiro.importacao_titulos import decodificar


class Ensaio(Exception):
    pass


def _brl(v):
    return 'R$ ' + f'{v:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


class Command(BaseCommand):
    help = 'Recarrega contas a pagar, a receber e extrato bancário dos relatórios do sistema antigo.'

    def add_arguments(self, parser):
        parser.add_argument('--pagar', required=True)
        parser.add_argument('--receber', required=True)
        parser.add_argument('--banco', required=True)
        parser.add_argument('--aplicar', action='store_true')
        parser.add_argument('--backup', default='')

    def handle(self, *args, **o):
        if o['aplicar'] and not o['backup']:
            raise CommandError('Com --aplicar, informe --backup (arquivo JSON da cópia).')
        textos = {k: decodificar(open(o[k], 'rb').read()) for k in ('pagar', 'receber', 'banco')}
        if o['aplicar']:
            n = carga_legado.copia(o['backup'])
            self.stdout.write(f'Cópia de {n} registros em {o["backup"]}')
        try:
            with transaction.atomic():
                apagados = carga_legado.limpar()
                self.stdout.write(f'Apagados: {apagados}; saldos iniciais zerados.')
                extrato, criadas = carga_legado.carregar_extrato(textos['banco'])
                for nome, qtd, abertura, final, saldo in extrato:
                    marca = 'ok' if final is None or saldo == final else f'DIFERENTE do relatório ({_brl(final)})'
                    self.stdout.write(f'  {nome}: {qtd} movimentos, abertura {_brl(abertura)}, saldo {_brl(saldo)} {marca}')
                if criadas:
                    self.stdout.write(f'  Contas criadas: {", ".join(criadas)}')
                pagar, sem_loja_p, rej_p = carga_legado.carregar_pagar(textos['pagar'])
                self.stdout.write(f'A pagar: {pagar["titulos"]} títulos ({_brl(pagar["valor"])}), {pagar["baixas"]} pagos com baixa'
                                  + (f'; sem conta para a baixa: {len(pagar["sem_conta"])}' if pagar['sem_conta'] else ''))
                receber, sem_loja_r, rej_r = carga_legado.carregar_receber(textos['receber'])
                self.stdout.write(f'A receber: {receber["titulos"]} títulos ({_brl(receber["valor"])}), '
                                  f'{receber["baixas"]} recebidos com baixa')
                for rotulo, sem, rej in (('pagar', sem_loja_p, rej_p), ('receber', sem_loja_r, rej_r)):
                    if sem:
                        self.stdout.write(f'  {rotulo}: filiais sem loja no portal: {dict(sem)}')
                    from collections import Counter
                    for motivo, qtd in Counter(m for _n, m in rej).most_common():
                        exemplos = ', '.join(str(n) for n, m in rej if m == motivo)[:120]
                        self.stdout.write(f'  {rotulo}: {qtd} linha(s) fora — {motivo} (linhas {exemplos})')
                caixa = carga_legado.conta_caixa()
                self.stdout.write(f'Conta {caixa.nome}: saldo {_brl(caixa.saldo())}')
                if not o['aplicar']:
                    raise Ensaio()
                auditoria.registrar(None, 'IMPORTAR', f'Recarga do Financeiro pelos relatórios do sistema antigo: '
                                    f'{pagar["titulos"]} a pagar, {receber["titulos"]} a receber, '
                                    f'{sum(x[1] for x in extrato)} movimentos bancários (antes: {apagados})'[:300],
                                    area='pagar')
        except Ensaio:
            self.stdout.write(self.style.WARNING('Ensaio: nada foi gravado (use --aplicar).'))
            return
        self.stdout.write(self.style.SUCCESS('Recarga gravada.'))
